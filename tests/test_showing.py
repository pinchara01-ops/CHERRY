import asyncio

from cherry.core.observation import Rect, UiElement
from cherry.core.shapes import ShapeKind
from cherry.desktop.fake import FakeDesktop, fake_observation
from cherry.providers.client import ModelTurn
from cherry.runtime.memory import ConversationMemory
from cherry.runtime.pipeline import TurnPipeline

SCREEN = fake_observation(
    elements=(
        UiElement("e1", "ListItem", "report.pdf", Rect(120, 100, 220, 140)),
        UiElement("e2", "TreeItem", "Archive", Rect(120, 300, 220, 340)),
    )
)


class Session:
    def __init__(self, text: str) -> None:
        self.text = text

    async def start(self, *_arguments) -> ModelTurn:
        return ModelTurn(self.text, ())


def run(text: str, desktop: FakeDesktop | None = None):
    desktop = desktop or FakeDesktop([SCREEN])
    memory = ConversationMemory()
    pipeline = TurnPipeline(lambda: Session(text), desktop, memory)
    return asyncio.run(pipeline.run("how do I?")), desktop, memory


def test_whatever_is_pointed_at_is_also_marked() -> None:
    result, _desktop, memory = run("Click this. [POINT:e1:report]")

    assert [(s.kind, s.bounds, s.label) for s in result.shapes] == [
        (ShapeKind.BOX, SCREEN.element("e1").bounds, "")
    ]
    assert result.area == SCREEN.bounds
    assert "drew on" not in memory.history()[0][0]


def test_a_bare_spot_gets_a_circle_and_no_pointer_no_mark() -> None:
    circled, _d, _m = run("Here. [POINT:200,150:spot]")
    silent, _d, _m = run("Done. [POINT:none]")

    assert circled.shapes[0].kind is ShapeKind.CIRCLE
    assert circled.shapes[0].bounds.center == (circled.point.x, circled.point.y)
    assert silent.shapes == ()


def test_a_drag_is_demonstrated_with_the_pointer_without_pressing() -> None:
    result, desktop, _memory = run(
        "Drag it here. [ARROW:e1,e2:Drag] [POINT:e1:grab this]"
    )
    start, end = SCREEN.element("e1").bounds.center, SCREEN.element("e2").bounds.center
    moves = [action[1:] for action in desktop.actions if action[0] == "move"]

    assert moves == [start, end, start, end, start]
    assert {action[0] for action in desktop.actions} == {"move"}
    assert [s.kind for s in result.shapes] == [ShapeKind.ARROW]


def test_moving_the_mouse_ends_the_demonstration() -> None:
    class Grabbing(FakeDesktop):
        def settle(self, seconds=None) -> None:
            self.pointer_moved = True

        def arm_takeover(self) -> None:
            pass

    desktop = Grabbing([SCREEN])
    run("Drag it. [ARROW:e1,e2:Drag] [POINT:none]", desktop)

    assert len([a for a in desktop.actions if a[0] == "move"]) == 1
