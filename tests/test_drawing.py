import asyncio
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from cherry.core.observation import Rect, UiElement
from cherry.core.shapes import Shape, ShapeKind
from cherry.core.tools import ModelTurn
from cherry.desktop.annotations import AnnotationOverlay
from cherry.desktop.fake import FakeDesktop, fake_observation
from cherry.runtime.context import ConversationMemory
from cherry.runtime.drawing import MAXIMUM_SHAPES, resolve_shapes
from cherry.runtime.pipeline import TurnPipeline
from cherry.runtime.reply import parse_reply

ELEMENT = UiElement("e1", "Button", "New", Rect(200, 100, 260, 140))


def test_drawing_tags_are_parsed_and_removed() -> None:
    reply = parse_reply(
        "Look here. [BOX:e1:New button] [CIRCLE:100,80,20:Dot] "
        "[ARROW:e1,200,150:Drag here] [BOX:10,20,30,40]"
    )

    assert reply.text == "Look here."
    assert [item.kind for item in reply.drawings] == [
        ShapeKind.BOX,
        ShapeKind.CIRCLE,
        ShapeKind.ARROW,
        ShapeKind.BOX,
    ]
    assert reply.drawings[2].targets == ("e1", (200, 150))
    assert reply.drawings[0].label == "New button"


def test_malformed_drawings_are_ignored() -> None:
    reply = parse_reply("[BOX:1,2] [CIRCLE:abc] [ARROW:e1] [BOX:e1,e2] ok")

    assert reply.drawings == ()
    assert reply.text == "ok"


def test_shapes_are_scaled_to_the_screen_and_bad_ones_skipped() -> None:
    observation = fake_observation(elements=(ELEMENT,))
    reply = parse_reply(
        "[BOX:e1:a] [BOX:200,150,200,150:to the edge] [ARROW:0,0,e1:b] [BOX:e9:missing]"
    )

    shapes, failed = resolve_shapes(observation, reply.drawings)

    assert failed == 1
    assert shapes[0].bounds == ELEMENT.bounds
    # Screenshot is half the 800x600 window at (100, 50); the far edge is clamped inside.
    assert shapes[1].bounds == Rect(500, 350, 898, 648)
    assert shapes[2].start == (100, 50)
    assert shapes[2].end == ELEMENT.bounds.center


def test_drawings_are_capped() -> None:
    reply = parse_reply("[BOX:e1] " * 10)

    shapes, _ = resolve_shapes(fake_observation(elements=(ELEMENT,)), reply.drawings)

    assert len(shapes) == MAXIMUM_SHAPES


def test_pipeline_returns_shapes_and_remembers_only_their_names() -> None:
    class Model:
        async def start(self, *_args):
            return ModelTurn(text="This is New. [BOX:e1:New button] [POINT:none]")

    memory = ConversationMemory()
    desktop = FakeDesktop([fake_observation(elements=(ELEMENT,))])
    pipeline = TurnPipeline(Model, desktop, memory)

    result = asyncio.run(pipeline.run("Highlight the New button"))

    assert result.shapes[0].bounds == ELEMENT.bounds
    assert result.area and result.window_handle == 100
    exchange = memory.history()[0]
    assert "drew on: New button" in exchange.user
    assert "[BOX" not in exchange.assistant


def test_overlay_covers_the_window_and_clears() -> None:
    app = QApplication.instance() or QApplication([])
    overlay = AnnotationOverlay()
    box = Shape(ShapeKind.BOX, "Here", Rect(120, 70, 180, 100))
    arrow = Shape(ShapeKind.ARROW, "", Rect(0, 0, 10, 10), (110, 60), (300, 200))

    overlay.draw((box, arrow), Rect(100, 50, 500, 350))
    app.processEvents()
    overlay.grab()  # exercises painting

    assert overlay.isVisible() and overlay.shape_count == 2
    assert overlay.width() >= 300
    overlay.clear()
    assert not overlay.isVisible() and overlay.shape_count == 0
