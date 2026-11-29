import asyncio
from collections.abc import Sequence
from typing import Any

from cherry.core.agent import AgentRunner
from cherry.core.models import InteractionMode, ToolRisk
from cherry.core.tools import ModelTurn, ToolCall, ToolCallResult, ToolDefinition


class ScriptedSession:
    def __init__(self, turns: list[ModelTurn]) -> None:
        self.turns = iter(turns)
        self.results: list[ToolCallResult] = []
        self.system_prompt = ""

    async def start(
        self,
        system_prompt: str,
        user_prompt: str,
        tools: Sequence[ToolDefinition],
        screen_image: str | None = None,
    ) -> ModelTurn:
        self.system_prompt = system_prompt
        assert system_prompt
        assert user_prompt
        assert tools
        del screen_image
        return next(self.turns)

    async def continue_with_results(
        self,
        results: Sequence[ToolCallResult],
        tools: Sequence[ToolDefinition],
    ) -> ModelTurn:
        self.results.extend(results)
        return next(self.turns)


class RecordingExecutor:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def execute(self, tool: ToolDefinition, arguments: dict[str, Any]) -> str:
        self.calls.append((tool.name, arguments))
        return "done"


def _tool(risk: ToolRisk, trusted: bool = True) -> ToolDefinition:
    return ToolDefinition(
        name="test_tool",
        description="Test tool",
        input_schema={"type": "object"},
        risk=risk,
        source="test",
        trusted=trusted,
    )


def test_act_mode_executes_trusted_write_and_finishes() -> None:
    tool = _tool(ToolRisk.WRITE)
    model = ScriptedSession(
        [
            ModelTurn(tool_calls=(ToolCall("call-1", tool.name, {"value": 1}),)),
            ModelTurn(text="Completed."),
        ]
    )
    executor = RecordingExecutor()
    runner = AgentRunner(model, executor, InteractionMode.ACT)

    result = asyncio.run(runner.run("Do it", [tool], "test.exe", "Test"))

    assert result.text == "Completed."
    assert executor.calls == [("test_tool", {"value": 1})]
    assert model.results[0].output == "done"


def test_guide_mode_blocks_write_and_tells_model() -> None:
    tool = _tool(ToolRisk.WRITE)
    model = ScriptedSession(
        [
            ModelTurn(tool_calls=(ToolCall("call-1", tool.name, {}),)),
            ModelTurn(text="Switch to Act mode."),
        ]
    )
    executor = RecordingExecutor()
    runner = AgentRunner(model, executor, InteractionMode.GUIDE)

    result = asyncio.run(runner.run("Do it", [tool], "test.exe", "Test"))

    assert result.executions[0].blocked
    assert "Act mode" in model.results[0].output
    assert executor.calls == []


def test_untrusted_write_uses_approval_callback() -> None:
    tool = _tool(ToolRisk.WRITE, trusted=False)
    model = ScriptedSession(
        [
            ModelTurn(tool_calls=(ToolCall("call-1", tool.name, {}),)),
            ModelTurn(text="Approval was rejected."),
        ]
    )
    executor = RecordingExecutor()
    approvals = []
    runner = AgentRunner(
        model,
        executor,
        InteractionMode.ACT,
        approval_callback=lambda proposed, arguments: approvals.append(
            (proposed.name, arguments)
        )
        or False,
    )

    asyncio.run(runner.run("Do it", [tool], "test.exe", "Test"))

    assert approvals == [("test_tool", {})]
    assert executor.calls == []


def test_auto_mode_chooses_act_when_model_requests_a_trusted_write() -> None:
    tool = _tool(ToolRisk.WRITE)
    model = ScriptedSession(
        [
            ModelTurn(tool_calls=(ToolCall("call-1", tool.name, {}),)),
            ModelTurn(text="Opened it."),
        ]
    )
    progress: list[str] = []
    executor = RecordingExecutor()
    runner = AgentRunner(
        model,
        executor,
        InteractionMode.AUTO,
        progress_callback=progress.append,
    )

    result = asyncio.run(runner.run("Open it", [tool], "test.exe", "Test"))

    assert executor.calls == [("test_tool", {})]
    assert result.effective_mode is InteractionMode.ACT
    assert "least-powerful" in model.system_prompt
    assert any("Auto selected Act" in message for message in progress)
