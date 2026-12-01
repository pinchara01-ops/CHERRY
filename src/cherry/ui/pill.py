"""CHERRY's floating pill: drag it anywhere, drop things on it, talk or type from it."""

import json
import os
from enum import StrEnum
from math import sin
from pathlib import Path

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QMenu, QWidget

from cherry.desktop.capture import exclude_from_capture

IDLE_SIZE = (16, 64)
OPEN_SIZE = (48, 182)
DRAG_DISTANCE = 6
ACCENT = QColor("#ff6b8a")
BACK = QColor(42, 17, 29, 238)
TEXT = QColor("#fff4ec")


class PillState(StrEnum):
    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"
    POINTING = "pointing"
    OFFERING = "offering"
    HAPPY = "happy"
    ERROR = "error"


BUSY_COLOURS = {
    PillState.LISTENING: QColor("#ffc83d"),
    PillState.THINKING: QColor("#ff6b8a"),
    PillState.SPEAKING: QColor("#8fd16a"),
    PillState.POINTING: QColor("#ffc83d"),
    PillState.OFFERING: QColor("#ffc83d"),
    PillState.HAPPY: QColor("#8fd16a"),
    PillState.ERROR: QColor("#ff4d4d"),
}


def default_pill_path() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    base = Path(local) if local else Path.home() / ".cherry"
    return base / "CHERRY" / "pill.json"


def keep_on_screen(position: QPoint, size: tuple[int, int], area: QRect) -> QPoint:
    return QPoint(
        max(area.left(), min(position.x(), area.right() - size[0] + 1)),
        max(area.top(), min(position.y(), area.bottom() - size[1] + 1)),
    )


class CherryPill(QWidget):
    talk_requested = Signal()
    type_requested = Signal()
    stop_requested = Signal()
    open_requested = Signal()
    files_dropped = Signal(list)
    text_dropped = Signal(str)

    # Buttons shown when open, top to bottom: (symbol, tooltip, signal name).
    BUTTONS = (
        ("\U0001f3a4", "talk", "talk_requested"),
        ("✎", "type", "type_requested"),
        ("■", "stop", "stop_requested"),
        ("☰", "open CHERRY", "open_requested"),
    )

    def __init__(self, store: Path | None = None) -> None:
        super().__init__()
        self.store = store
        self.state = PillState.IDLE
        self.expanded = False
        self._anchor: QPoint | None = None  # centre of the pill, where the user put it
        self._press: QPoint | None = None
        self._dragged = False
        self._dropping = False
        self._phase = 0.0
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setToolTip("CHERRY: drag me, or drop a file or text here")
        self._animation = QTimer(self)
        self._animation.timeout.connect(self._tick)
        self._load()

    # --- position -------------------------------------------------------

    def _load(self) -> None:
        if not self.store or not self.store.exists():
            return
        try:
            data = json.loads(self.store.read_text(encoding="utf-8"))
            self._anchor = QPoint(int(data["x"]), int(data["y"]))
        except (OSError, ValueError, KeyError, TypeError):
            self._anchor = None

    def _save(self) -> None:
        if not self.store or self._anchor is None:
            return
        try:
            self.store.parent.mkdir(parents=True, exist_ok=True)
            self.store.write_text(
                json.dumps({"x": self._anchor.x(), "y": self._anchor.y()}), encoding="utf-8"
            )
        except OSError:
            pass  # Only the position is lost.

    def summon(self) -> None:
        if self._anchor is None:
            screen = QGuiApplication.primaryScreen()
            if not screen:
                return
            area = screen.availableGeometry()
            self._anchor = QPoint(area.right() - 20, area.center().y())
        self._layout()
        self.show()
        exclude_from_capture(int(self.winId()))
        self.raise_()

    def _layout(self) -> None:
        size = OPEN_SIZE if self.expanded else IDLE_SIZE
        anchor = self._anchor or QPoint(0, 0)
        screen = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
        position = anchor - QPoint(size[0] // 2, size[1] // 2)
        if screen:
            position = keep_on_screen(position, size, screen.availableGeometry())
        self.setFixedSize(*size)
        self.move(position)
        self.update()

    def set_expanded(self, expanded: bool) -> None:
        if expanded != self.expanded:
            self.expanded = expanded
            self._layout()

    def set_state(self, state: PillState) -> None:
        self.state = state
        if state is PillState.IDLE:
            self._animation.stop()
        elif not self._animation.isActive():
            self._animation.start(60)
        self.update()

    def _tick(self) -> None:
        self._phase += 0.35
        self.update()

    # --- mouse ----------------------------------------------------------

    def button_at(self, y: int) -> int | None:
        if not self.expanded:
            return None
        index = (y - 4) // (OPEN_SIZE[1] // len(self.BUTTONS))
        return index if 0 <= index < len(self.BUTTONS) else None

    def enterEvent(self, event) -> None:  # noqa: N802
        del event
        self.set_expanded(True)

    def leaveEvent(self, event) -> None:  # noqa: N802
        del event
        if self._press is None and not self._dropping:
            self.set_expanded(False)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = event.globalPosition().toPoint()
            self._dragged = False

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._press is None:
            return
        here = event.globalPosition().toPoint()
        if not self._dragged and (here - self._press).manhattanLength() < DRAG_DISTANCE:
            return
        self._dragged = True
        self._anchor += here - self._press
        self._press = here
        self._layout()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton or self._press is None:
            return
        self._press = None
        if self._dragged:
            self._anchor = self.geometry().center()
            self._save()
            return
        index = self.button_at(int(event.position().y()))
        if index is None:
            self.type_requested.emit()
        else:
            getattr(self, self.BUTTONS[index][2]).emit()

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        menu = QMenu(self)
        for _symbol, label, signal in self.BUTTONS:
            menu.addAction(label.capitalize(), getattr(self, signal).emit)
        menu.addAction("Hide until CHERRY restarts", self.hide)
        menu.exec(event.globalPos())

    # --- drag and drop --------------------------------------------------

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        data = event.mimeData()
        if data.hasUrls() or data.hasText():
            # Copy only: nothing dragged here is ever moved or deleted.
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self._dropping = True
            self.set_expanded(True)

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        del event
        self._dropping = False
        self.set_expanded(False)

    def dropEvent(self, event) -> None:  # noqa: N802
        data = event.mimeData()
        self._dropping = False
        self.set_expanded(False)
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        paths = [url.toLocalFile() for url in data.urls() if url.isLocalFile()]
        if paths:
            self.files_dropped.emit(paths)
        elif data.hasText():
            self.text_dropped.emit(data.text())

    # --- drawing --------------------------------------------------------

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        body = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        radius = body.width() / 2
        colour = BUSY_COLOURS.get(self.state, ACCENT)
        painter.setPen(QPen(colour, 2))
        painter.setBrush(BACK)
        painter.drawRoundedRect(body, radius, radius)
        if not self.expanded:
            self._paint_activity(painter, colour)
            return
        slot = OPEN_SIZE[1] // len(self.BUTTONS)
        painter.setFont(QFont("Segoe UI Symbol", 14))
        for index, (symbol, _label, _signal) in enumerate(self.BUTTONS):
            painter.setPen(colour if index == 0 else TEXT)
            painter.drawText(
                QRect(0, 4 + index * slot, self.width(), slot),
                Qt.AlignmentFlag.AlignCenter,
                symbol,
            )

    def _paint_activity(self, painter: QPainter, colour: QColor) -> None:
        if self.state is PillState.IDLE:
            return
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(colour)
        centre = self.width() / 2
        for index in range(5):
            swing = (sin(self._phase + index * 0.9) + 1) / 2
            size = 2.0 + 4.0 * swing
            y = 14 + index * 9
            painter.drawEllipse(QRectF(centre - size / 2, y - size / 2, size, size))
