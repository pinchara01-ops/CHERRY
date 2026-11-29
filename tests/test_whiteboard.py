import asyncio
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from cherry.core.board import MAXIMUM_NODES, BoardKind, layers, outline, parse_board
from cherry.core.tools import ModelTurn
from cherry.desktop.fake import FakeDesktop
from cherry.runtime.memory import ConversationMemory
from cherry.runtime.pipeline import TurnPipeline
from cherry.runtime.reply import parse_reply
from cherry.ui.whiteboard import Card, Whiteboard, arrange

FLOW = {
    "kind": "flow",
    "title": "Paging",
    "nodes": [
        {"id": "a", "label": "Logical address", "detail": "Made by the CPU"},
        {"id": "b", "label": "Page table"},
        {"id": "c", "label": "TLB"},
        {"id": "d", "label": "Physical address"},
    ],
    "edges": [
        {"from": "a", "to": "b"},
        {"from": "a", "to": "c", "label": "fast path"},
        {"from": "b", "to": "d"},
        {"from": "c", "to": "d"},
        {"from": "d", "to": "missing"},
    ],
}
BAR = {
    "kind": "bar",
    "title": "Marks",
    "unit": "marks",
    "points": [{"label": "Unit 1", "value": 20}, {"label": "Unit 2", "value": 30}],
}


def board(data: dict):
    return parse_board(json.dumps(data))


def test_board_blocks_with_brackets_are_parsed_and_removed() -> None:
    reply = parse_reply(
        f"Paging maps pages. [BOARD]{json.dumps(FLOW)}[/BOARD] [BOX:1,2,3,4:line] [POINT:none]"
    )

    assert reply.text == "Paging maps pages."
    assert reply.board.title == "Paging"
    assert len(reply.drawings) == 1
    assert not reply.board_failed


@pytest.mark.parametrize(
    "body",
    [
        "not json",
        '{"kind":"pie","points":[]}',
        '{"kind":"flow","nodes":[]}',
        '{"kind":"bar","points":[{"label":"x","value":"many"}]}',
        '{"kind":"bar","points":[{"label":"x","value":1e999}]}',
        "[1, 2]",
    ],
)
def test_unusable_boards_are_dropped_not_fatal(body: str) -> None:
    reply = parse_reply(f"Text [BOARD]{body}[/BOARD]")

    assert reply.board is None and reply.board_failed
    assert reply.text == "Text"


def test_an_unclosed_block_never_leaks_json_to_the_user() -> None:
    reply = parse_reply('Here. [BOARD]{"kind":"flow"')

    assert reply.text == "Here."


def test_limits_and_dangling_edges() -> None:
    many = {"kind": "timeline", "nodes": [{"id": str(i), "label": "x"} for i in range(40)]}

    assert len(board(many).nodes) == MAXIMUM_NODES
    assert len(board(FLOW).edges) == 4


def test_flow_layers_follow_the_arrows_even_with_a_cycle() -> None:
    assert [[node.id for node in row] for row in layers(board(FLOW))] == [
        ["a"],
        ["b", "c"],
        ["d"],
    ]
    loop = dict(FLOW, edges=[{"from": "a", "to": "b"}, {"from": "b", "to": "a"}])
    assert sum(len(row) for row in layers(board(loop))) == 4


def test_mindmap_outline_lists_each_node_once_under_its_parent() -> None:
    mindmap = board(dict(FLOW, kind="mindmap"))

    rows = [(node.id, level, parent) for node, level, parent in outline(mindmap)]

    assert rows == [("a", 0, None), ("b", 1, "a"), ("d", 2, "b"), ("c", 1, "a")]


@pytest.mark.parametrize("kind", ["flow", "mindmap", "timeline"])
def test_cards_never_overlap_and_fit_the_panel(kind: str) -> None:
    QApplication.instance() or QApplication([])

    items, height = arrange(board(dict(FLOW, kind=kind)), 460)
    cards = [item.box for item in items if isinstance(item, Card)]

    assert len(cards) == 4
    for index, card in enumerate(cards):
        assert card.left() >= 0 and card.right() <= 460 and card.bottom() <= height
        assert not any(card.intersects(other) for other in cards[index + 1 :])


@pytest.mark.parametrize("data", [FLOW, BAR, dict(BAR, kind="line")])
def test_panel_draws_every_kind_and_offers_next(data: dict) -> None:
    app = QApplication.instance() or QApplication([])
    panel = Whiteboard()
    asked = []
    panel.next_requested.connect(lambda: asked.append(True))

    panel.present(board(data), "An explanation.", QRect(0, 0, 1500, 900), on_left=False)
    panel.canvas.progress = 1.0
    app.processEvents()
    panel.grab()
    panel.next_button.click()

    assert panel.isVisible() and panel.x() > 750
    assert panel.canvas.board.kind is BoardKind(data["kind"])
    assert asked == [True]
    panel.hide()


def test_lesson_continues_with_what_was_on_the_board() -> None:
    class Model:
        def __init__(self) -> None:
            self.histories = []

        async def start(self, _system, _prompt, _tools, _image, history):
            self.histories.append(history)
            return ModelTurn(text=f"Idea. [BOARD]{json.dumps(BAR)}[/BOARD] [POINT:none]")

    model = Model()
    pipeline = TurnPipeline(lambda: model, FakeDesktop(), ConversationMemory())

    first = asyncio.run(pipeline.run("Teach me this syllabus"))
    asyncio.run(pipeline.run("next"))

    assert first.board.title == "Marks"
    remembered_user, remembered_answer = model.histories[1][0]
    assert "whiteboard: bar 'Marks' showing Unit 1=20, Unit 2=30" in remembered_user
    assert remembered_answer == "Idea."


def test_a_long_explanation_scrolls_below_the_diagram() -> None:
    app = QApplication.instance() or QApplication([])
    panel = Whiteboard()
    tall = {"kind": "timeline", "nodes": [{"id": str(i), "label": "Step"} for i in range(9)]}

    panel.present(board(tall), "A long sentence to wrap. " * 60, QRect(0, 0, 1500, 700), False)
    app.processEvents()

    assert panel.explanation.geometry().top() >= panel.canvas.geometry().bottom()
    assert panel.scroll.verticalScrollBar().maximum() > 0
    panel.hide()
