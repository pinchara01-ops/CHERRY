"""Drag a box around part of the screen."""

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from cherry.core.observation import Rect
from cherry.desktop.capture import exclude_from_capture

SMALLEST = 12


def to_physical(local: QRect, screen_geometry: QRect, ratio: float) -> Rect:
    """A box in one screen's scaled coordinates, as physical screen pixels."""

    left = screen_geometry.x() + round(local.left() * ratio)
    top = screen_geometry.y() + round(local.top() * ratio)
    return Rect(
        left,
        top,
        left + round(local.width() * ratio),
        top + round(local.height() * ratio),
    )


class RegionPicker(QWidget):
    picked = Signal(object)
    """A Rect in physical screen pixels."""
    cancelled = Signal()

    def __init__(self, instruction: str) -> None:
        super().__init__()
        self.instruction = instruction
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self._start: QPoint | None = None
        self._box = QRect()
        self._screen = None

    def begin(self) -> None:
        self._screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if not self._screen:
            self.cancelled.emit()
            return
        self.setGeometry(self._screen.geometry())
        self.show()
        exclude_from_capture(int(self.winId()))
        self.raise_()
        self.activateWindow()

    def _finish(self, region: Rect | None) -> None:
        self.hide()
        if region:
            self.picked.emit(region)
        else:
            self.cancelled.emit()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self._finish(None)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            self._finish(None)
            return
        self._start = event.position().toPoint()
        self._box = QRect()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._start is not None:
            self._box = QRect(self._start, event.position().toPoint()).normalized()
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._start is None:
            return
        box = QRect(self._start, event.position().toPoint()).normalized()
        self._start = None
        if box.width() < SMALLEST or box.height() < SMALLEST or not self._screen:
            self._finish(None)
            return
        self._finish(to_physical(box, self._screen.geometry(), self._screen.devicePixelRatio()))

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(20, 5, 12, 90))
        if not self._box.isNull():
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            painter.fillRect(self._box, QColor(0, 0, 0, 1))  # clear, but still clickable
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            painter.setPen(QPen(QColor("#ff3d71"), 2))
            painter.drawRect(self._box)
        painter.setPen(QColor("white"))
        font = painter.font()
        font.setPointSize(14)
        painter.setFont(font)
        painter.drawText(
            self.rect().adjusted(0, 40, 0, 0),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
            f"{self.instruction}   (Esc to cancel)",
        )
