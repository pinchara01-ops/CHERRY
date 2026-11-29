import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication

from cherry.desktop.overlay import CursorCompanionOverlay
from cherry.runtime.pipeline import ScreenPoint
from cherry.runtime.point_watch import PointState, PointWatcher
from cherry.runtime.reply import parse_reply


def test_reply_tags_are_parsed_and_removed() -> None:
    reply = parse_reply(
        "Open the Media Pool. [POINT:120,45:Media Pool] [GOAL:Import a clip] [TASK:done]"
    )

    assert reply.text == "Open the Media Pool."
    assert (reply.point.x, reply.point.y, reply.point.label) == (120, 45, "Media Pool")
    assert reply.goal == "Import a clip"
    assert reply.task_done


def test_element_points_and_empty_points() -> None:
    assert parse_reply("[POINT:e12:Save]").point.element_id == "e12"
    assert parse_reply("Nothing to show. [POINT:none]").point is None


def test_pointed_hint_follows_its_window_and_notices_the_click() -> None:
    watcher = PointWatcher(ScreenPoint(300, 200, "Save", 100), button_down=False)

    assert watcher.update(100, False, (0, 0)) is PointState.VISIBLE
    assert watcher.update(555, True, (300, 200)) is PointState.HIDDEN
    assert watcher.update(100, False, (0, 0)) is PointState.VISIBLE
    assert watcher.update(100, True, (900, 900)) is PointState.VISIBLE
    assert watcher.update(100, False, (900, 900)) is PointState.VISIBLE
    assert watcher.update(100, True, (310, 205)) is PointState.CLICKED


def test_overlay_wraps_long_labels() -> None:
    app = QApplication.instance() or QApplication([])
    overlay = CursorCompanionOverlay()

    overlay.point_to(
        QPoint(400, 300), "Click Media Pool to open the panel before importing your image"
    )
    app.processEvents()

    assert overlay.width() <= 380
    assert overlay.height() > 58
