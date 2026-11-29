import asyncio
from dataclasses import replace

import pytest

from cherry.core.models import ScreenPermission, ToolRisk
from cherry.core.observation import Rect, UiElement
from cherry.core.tools import ModelTurn, ToolCall
from cherry.desktop.fake import FakeDesktop, fake_observation
from cherry.runtime.memory import ConversationMemory
from cherry.runtime.pipeline import TurnPipeline
from cherry.runtime.safety import assess

# The screenshot is half scale, so pixel (60, 40) lands on screen (220, 130).
DELETE = UiElement("e1", "Button", "Delete (Del)", Rect(200, 100, 260, 140))
NEW = UiElement("e2", "Button", "New", Rect(300, 100, 360, 140))
WINDOW = fake_observation(elements=(DELETE, NEW))


def risk_of(name: str, arguments: dict, **changes) -> ToolRisk | None:
    found = assess(name, arguments, replace(WINDOW, **changes))
    return found.risk if found else None


@pytest.mark.parametrize("arguments", [{"element_id": "e1"}, {"x": 60, "y": 40}])
def test_clicking_delete_is_risky_by_id_or_by_pixels(arguments: dict) -> None:
    assert risk_of("desktop_click", arguments) is ToolRisk.DESTRUCTIVE


def test_ordinary_actions_are_not_flagged() -> None:
    assert risk_of("desktop_click", {"element_id": "e2"}) is None
    assert risk_of("desktop_press_keys", {"keys": ["enter"]}) is None
    assert risk_of("desktop_type_text", {"text": "line one\nline two"}) is None
    assert risk_of("desktop_press_keys", {"keys": ["ctrl", "shift", "n"]}) is None


@pytest.mark.parametrize(
    ("keys", "changes", "risk"),
    [
        (["shift", "delete"], {}, ToolRisk.DESTRUCTIVE),
        (["ctrl", "enter"], {}, ToolRisk.EXTERNAL),
        (["enter"], {"application": "WhatsApp.exe"}, ToolRisk.EXTERNAL),
        (["enter"], {"application": "pwsh.exe"}, ToolRisk.DESTRUCTIVE),
        (["enter"], {"title": "Delete File"}, ToolRisk.DESTRUCTIVE),
    ],
)
def test_risky_keys(keys: list[str], changes: dict, risk: ToolRisk) -> None:
    assert risk_of("desktop_press_keys", {"keys": keys}, **changes) is risk


def test_selecting_a_file_with_a_risky_name_is_not_flagged() -> None:
    item = UiElement("e3", "ListItem", "delete-me", Rect(200, 100, 260, 140))

    assert risk_of("desktop_click", {"element_id": "e3"}, elements=(item,)) is None


def test_the_model_can_raise_but_never_lower_the_risk() -> None:
    assert (
        risk_of("desktop_click", {"element_id": "e2", "effect": "sends_or_spends"})
        is ToolRisk.EXTERNAL
    )
    assert (
        risk_of("desktop_click", {"element_id": "e1", "effect": "normal"})
        is ToolRisk.DESTRUCTIVE
    )


class Model:
    def __init__(self, *turns: ModelTurn) -> None:
        self.turns = list(turns)
        self.results = []

    async def start(self, *_args):
        return self.turns.pop(0)

    async def continue_with_results(self, results, *_args):
        self.results.extend(results)
        return self.turns.pop(0)


def click(element_id: str) -> ModelTurn:
    return ModelTurn(
        tool_calls=(ToolCall("c", "desktop_click", {"element_id": element_id}),)
    )


def run(model: Model, desktop: FakeDesktop, answers: list[bool], **options):
    asked = []

    def consent(request):
        asked.append(request)
        return answers[len(asked) - 1]

    memory = options.pop("memory", ConversationMemory())
    pipeline = TurnPipeline(lambda: model, desktop, memory, consent=consent, **options)
    asyncio.run(pipeline.run("Delete the old file"))
    return asked, [action for action in desktop.actions if action[0] == "click"]


def test_delete_is_asked_even_after_the_task_was_allowed() -> None:
    model = Model(click("e2"), click("e1"), click("e1"), ModelTurn(text="ok"))

    asked, clicks = run(model, FakeDesktop([WINDOW]), [True, True, True])

    assert [request.covers_task for request in asked] == [True, False, False]
    assert "Delete (Del)" in asked[1].reason
    assert len(clicks) == 3


def test_one_yes_for_a_delete_does_not_allow_other_actions() -> None:
    model = Model(click("e1"), click("e2"), ModelTurn(text="ok"))

    asked, clicks = run(model, FakeDesktop([WINDOW]), [True, False])

    assert [request.covers_task for request in asked] == [False, True]
    assert len(clicks) == 1


def test_refusing_a_delete_stops_it_but_not_the_task() -> None:
    model = Model(click("e1"), click("e2"), ModelTurn(text="ok"))

    asked, clicks = run(model, FakeDesktop([WINDOW]), [False, True])

    assert len(asked) == 2
    assert clicks == [("click", 330, 120, "left", 1)]
    assert "refused this action" in model.results[0].output


def test_a_menu_that_closed_is_not_clicked_blindly_and_is_not_asked_twice() -> None:
    closed = fake_observation(elements=(NEW,))
    # See the menu, find it gone after the question, reopen it, then retry.
    desktop = FakeDesktop([WINDOW, closed, closed, WINDOW, WINDOW])
    model = Model(click("e1"), click("e2"), click("e1"), ModelTurn(text="ok"))

    asked, clicks = run(model, desktop, [True, True])

    assert "screen changed while asking" in model.results[0].output
    assert [request.covers_task for request in asked] == [False, True]
    assert clicks == [("click", 330, 120, "left", 1), ("click", 230, 120, "left", 1)]


def test_never_permission_does_not_even_ask() -> None:
    model = Model(click("e1"), ModelTurn(text="ok"))

    asked, clicks = run(
        model, FakeDesktop([WINDOW]), [], screen_permission=ScreenPermission.NEVER
    )

    assert asked == [] and clicks == []
