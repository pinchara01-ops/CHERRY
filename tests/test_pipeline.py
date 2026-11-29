import asyncio
import sys
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from cherry.core.models import ScreenPermission, ToolRisk
from cherry.core.observation import Rect, UiElement
from cherry.core.tools import ModelTurn, ToolCall, ToolCallResult, ToolDefinition
from cherry.desktop.fake import FakeDesktop, fake_observation
from cherry.integrations.catalog import build_tool_catalog
from cherry.integrations.executor import McpToolExecutor
from cherry.integrations.models import McpServerConfig, McpTransport
from cherry.runtime.context import ConversationMemory, TaskStatus
from cherry.runtime.pipeline import ToolSet, TurnPipeline, TurnStatus


class ScriptedModel:
    """Hands out scripted replies and records everything the pipeline sent."""

    def __init__(self, *turns: ModelTurn) -> None:
        self.turns = list(turns)
        self.prompts: list[str] = []
        self.images: list[str | None] = []
        self.histories: list[tuple] = []
        self.results: list[ToolCallResult] = []
        self.on_reply = lambda: None

    async def start(self, system_prompt, user_prompt, tools, screen_image=None, history=()):
        del system_prompt, tools
        self.prompts.append(user_prompt)
        self.images.append(screen_image)
        self.histories.append(tuple(history))
        return self._next()

    async def continue_with_results(
        self,
        results: Sequence[ToolCallResult],
        tools,
        follow_up: str = "",
        screen_image: str | None = None,
    ) -> ModelTurn:
        del tools
        self.results.extend(results)
        self.prompts.append(follow_up)
        self.images.append(screen_image)
        return self._next()

    def _next(self) -> ModelTurn:
        self.on_reply()
        return self.turns.pop(0)


def say(text: str) -> ModelTurn:
    return ModelTurn(text=text)


def use(*calls: tuple[str, dict]) -> ModelTurn:
    return ModelTurn(
        tool_calls=tuple(
            ToolCall(f"call-{index}", name, arguments)
            for index, (name, arguments) in enumerate(calls)
        )
    )


CLICK = ("desktop_click", {"x": 200, "y": 150, "expect": "A menu"})


def build(model: ScriptedModel, desktop: FakeDesktop, memory=None, **options) -> TurnPipeline:
    options.setdefault("consent", lambda _request: True)
    return TurnPipeline(lambda: model, desktop, memory or ConversationMemory(), **options)


def run(pipeline: TurnPipeline, request: str = "Open the menu"):
    return asyncio.run(pipeline.run(request))


def test_every_action_is_followed_by_a_fresh_observation() -> None:
    desktop = FakeDesktop(
        [fake_observation(title="before"), fake_observation(title="after")]
    )
    model = ScriptedModel(use(CLICK), say("The menu is open. [POINT:none] [TASK:done]"))

    result = run(build(model, desktop))

    assert desktop.actions == [("click", 500, 350, "left", 1)]
    assert desktop.observe_count == 2
    assert model.images[0] != model.images[1]
    assert "'after'" in model.prompts[1]
    assert "Expected after it: A menu" in model.prompts[1]
    assert result.task_done and result.steps == 1


def test_only_one_action_runs_per_step() -> None:
    desktop = FakeDesktop()
    model = ScriptedModel(
        use(CLICK, ("desktop_type_text", {"text": "x"})), say("[POINT:none]")
    )

    run(build(model, desktop))

    assert [action[0] for action in desktop.actions] == ["click"]
    assert model.results[1].is_error
    assert "one action per step" in model.results[1].output


def test_follow_up_keeps_the_goal_and_history_without_coordinates() -> None:
    element = UiElement("e1", "Button", "New", Rect(200, 100, 260, 140))
    desktop = FakeDesktop([fake_observation(elements=(element,))])
    memory = ConversationMemory()
    model = ScriptedModel(say("Press New. [POINT:e1:New button]"), say("[POINT:none]"))
    pipeline = build(model, desktop, memory)

    first = run(pipeline, "How do I make a folder?")
    run(pipeline, "next")

    assert first.point and (first.point.x, first.point.y) == (230, 120)
    assert desktop.actions[0] == ("move", 230, 120)
    assert "CURRENT TASK (active): How do I make a folder?" in model.prompts[1]
    remembered_user, remembered_answer = model.histories[1][0]
    assert remembered_user.startswith("How do I make a folder?")
    assert "pointed at: New button" in remembered_user
    assert remembered_answer == "Press New."


def test_a_finished_task_lets_the_next_request_set_a_new_goal() -> None:
    memory = ConversationMemory()
    model = ScriptedModel(say("Done. [TASK:done]"), say("Sure."))
    pipeline = build(model, FakeDesktop(), memory)

    run(pipeline, "First goal")
    run(pipeline, "Second goal")

    assert memory.task.goal == "Second goal"
    assert memory.task.status is TaskStatus.ACTIVE


def test_consent_is_asked_once_per_task() -> None:
    asked = []
    model = ScriptedModel(use(CLICK), use(CLICK), say("one"), use(CLICK), say("two"))
    pipeline = build(
        model, FakeDesktop(), consent=lambda request: asked.append(request) or True
    )

    run(pipeline)
    run(pipeline, "continue")

    assert len(asked) == 1
    assert asked[0].covers_task


def test_a_new_goal_asks_for_consent_again() -> None:
    asked = []
    model = ScriptedModel(
        use(CLICK), say("[TASK:done]"), use(CLICK), say("[TASK:done]")
    )
    pipeline = build(
        model, FakeDesktop(), consent=lambda request: asked.append(request) or True
    )

    run(pipeline, "First")
    run(pipeline, "Second")

    assert len(asked) == 2


def test_declined_consent_blocks_actions_and_is_not_asked_again() -> None:
    asked = []
    desktop = FakeDesktop()
    model = ScriptedModel(use(CLICK), use(CLICK), say("Click it yourself."))
    pipeline = build(
        model, desktop, consent=lambda request: asked.append(request) or False
    )

    result = run(pipeline)

    assert desktop.actions == []
    assert len(asked) == 1
    assert all(record.blocked for record in result.executions)


def test_never_permission_blocks_a_click_the_model_invents() -> None:
    desktop = FakeDesktop()
    model = ScriptedModel(use(CLICK), say("I can only guide."))

    run(build(model, desktop, screen_permission=ScreenPermission.NEVER))

    assert desktop.actions == []
    assert "Unknown or unavailable tool" in model.results[0].output


@pytest.mark.parametrize(
    ("attribute", "reason"), [("escape", "Esc"), ("pointer_moved", "moved the mouse")]
)
def test_user_takeover_pauses_and_revokes_consent(attribute: str, reason: str) -> None:
    desktop = FakeDesktop()
    memory = ConversationMemory()
    model = ScriptedModel(use(CLICK), say("unused"))
    # The user takes over while the model is thinking about the first step.
    model.on_reply = lambda: setattr(desktop, attribute, True)
    memory.begin_turn("Open the menu").screen_consent = True

    result = run(build(model, desktop, memory))

    assert result.status is TurnStatus.PAUSED
    assert reason in result.text
    assert desktop.actions == []
    assert memory.task.status is TaskStatus.PAUSED
    assert memory.task.screen_consent is None
    assert memory.task.goal == "Open the menu"


def test_switching_windows_mid_step_stops_the_input_and_reobserves() -> None:
    desktop = FakeDesktop(
        [fake_observation(100, "Editor"), fake_observation(200, "Browser")]
    )
    model = ScriptedModel(use(CLICK), say("You switched windows. [POINT:none]"))
    model.on_reply = lambda: setattr(desktop, "foreground", 200)

    run(build(model, desktop))

    assert desktop.actions == []
    assert "active window changed" in model.results[0].output
    assert "'Browser'" in model.prompts[1]


def test_step_limit_stops_a_runaway_loop() -> None:
    model = ScriptedModel(*[use(CLICK)] * 4)

    result = run(build(model, FakeDesktop(), maximum_steps=2))

    assert result.status is TurnStatus.STEP_LIMIT
    assert result.steps == 2


def test_a_failed_turn_is_remembered() -> None:
    memory = ConversationMemory()
    model = ScriptedModel()
    pipeline = build(model, FakeDesktop(), memory)

    with pytest.raises(IndexError):
        run(pipeline)

    assert memory.task.status is TaskStatus.PAUSED
    assert "stopped by an error" in memory.history()[0].assistant


def test_untrusted_connector_write_is_approved_per_call() -> None:
    tool = ToolDefinition(
        "mcp_x_write", "Write", {"type": "object"}, ToolRisk.WRITE, "mcp:x"
    )
    asked = []
    executed: list[dict[str, Any]] = []

    class Executor:
        async def execute(self, _tool, arguments):
            executed.append(arguments)
            return "written"

    async def tools(_application: str) -> ToolSet:
        return ToolSet((tool,))

    model = ScriptedModel(
        use(("mcp_x_write", {"n": 1})), use(("mcp_x_write", {"n": 2})), say("ok")
    )
    pipeline = build(
        model,
        FakeDesktop(),
        tool_provider=tools,
        tool_executor=Executor(),
        consent=lambda request: asked.append(request) or True,
    )

    run(pipeline)

    assert [request.covers_task for request in asked] == [False, False]
    assert executed == [{"n": 1}, {"n": 2}]


def test_real_stdio_mcp_server_runs_inside_the_loop() -> None:
    fixture = Path(__file__).parent / "fixtures" / "echo_mcp.py"
    server = McpServerConfig(
        id="test-echo",
        name="Test echo",
        transport=McpTransport.STDIO,
        command=sys.executable,
        args=[str(fixture)],
        trusted=True,
    )

    async def tools(_application: str) -> ToolSet:
        return await build_tool_catalog([server])

    model = ScriptedModel(
        use(("mcp_test-echo_echo", {"text": "round trip"})), say("It said it back.")
    )
    pipeline = build(
        model,
        FakeDesktop(),
        tool_provider=tools,
        tool_executor=McpToolExecutor([server]),
    )

    result = run(pipeline)

    assert not result.executions[0].blocked
    assert "round trip" in model.results[0].output


def test_stop_interrupts_a_slow_model_call() -> None:
    stop = threading.Event()
    memory = ConversationMemory()

    class SlowModel(ScriptedModel):
        async def start(self, *args, **kwargs):
            stop.set()
            await asyncio.sleep(30)
            raise AssertionError("the call should have been cancelled")

    desktop = FakeDesktop()
    result = run(build(SlowModel(), desktop, memory, stop_requested=stop))

    assert result.status is TurnStatus.PAUSED
    assert "Stop" in result.text
    assert desktop.actions == []
    assert memory.task.status is TaskStatus.PAUSED


def test_stop_during_the_consent_question_prevents_the_action() -> None:
    stop = threading.Event()
    desktop = FakeDesktop()
    model = ScriptedModel(use(CLICK), say("unused"))
    pipeline = build(
        model,
        desktop,
        consent=lambda _request: stop.set() or True,
        stop_requested=stop,
    )

    result = run(pipeline)

    assert result.status is TurnStatus.PAUSED
    assert desktop.actions == []
