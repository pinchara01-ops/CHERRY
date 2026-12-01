"""Classmates' pointers and sketches, drawn over the host's screen. Nothing is clicked."""

import time
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QPainter,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import QWidget

from cherry.core.observation import Rect
from cherry.desktop.capture import exclude_from_capture
from cherry.desktop.overlay import to_logical

CURSOR_SECONDS = 4
STROKE_SECONDS = 8
COLOURS = ("#3dd6ff", "#ffd23d", "#7dff6b", "#c58bff", "#ff9a3d", "#ffffff")


@dataclass
class Mark:
    name: str
    points: tuple[tuple[int, int], ...]
    """Physical screen pixels; one point for a cursor."""
    expires: float


def place(area: Rect, x: float, y: float) -> tuple[int, int]:
    return area.left + round(x * area.width), area.top + round(y * area.height)


def colour_for(identifier: str) -> QColor:
    return QColor(COLOURS[sum(identifier.encode()) % len(COLOURS)])


class GhostLayer(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
        )
        self.cursors: dict[str, Mark] = {}
        self.strokes: list[tuple[str, Mark]] = []
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.expire)

    def move_cursor(self, identifier: str, name: str, point: tuple[int, int]) -> None:
        self.cursors[identifier] = Mark(name, (point,), time.monotonic() + CURSOR_SECONDS)
        self._show()

    def add_stroke(
        self, identifier: str, name: str, points: tuple[tuple[int, int], ...]
    ) -> None:
        mark = Mark(name, points, time.monotonic() + STROKE_SECONDS)
        self.strokes = [*self.strokes, (identifier, mark)][-12:]
        self._show()

    def _show(self) -> None:
        if not self.isVisible():
            union = QRect()
            for screen in QGuiApplication.screens():
                union = union.united(screen.geometry())
            self.setGeometry(union)
            self.show()
            exclude_from_capture(int(self.winId()))
        self.raise_()
        if not self.timer.isActive():
            self.timer.start(200)
        self.update()

    def clear(self) -> None:
        self.cursors.clear()
        self.strokes.clear()
        self.timer.stop()
        self.hide()

    def expire(self, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        self.cursors = {k: v for k, v in self.cursors.items() if v.expires > now}
        self.strokes = [pair for pair in self.strokes if pair[1].expires > now]
        if not self.cursors and not self.strokes:
            self.clear()
        else:
            self.update()

    def _local(self, point: tuple[int, int]) -> QPointF:
        return QPointF(to_logical(*point) - self.pos())

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for identifier, mark in self.strokes:
            pen = QPen(colour_for(identifier), 4)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPolyline(QPolygonF([self._local(p) for p in mark.points]))
        font = QFont("Segoe UI", 10, QFont.Weight.Bold)
        painter.setFont(font)
        for identifier, mark in self.cursors.items():
            tip = self._local(mark.points[0])
            colour = colour_for(identifier)
            arrow = [(0, 0), (0, 22), (6, 17), (10, 26), (14, 24), (10, 15), (17, 15)]
            painter.setPen(QPen(QColor("#12060c"), 1.5))
            painter.setBrush(QColor(colour.red(), colour.green(), colour.blue(), 200))
            painter.drawPolygon(QPolygonF([tip + QPointF(*step) for step in arrow]))
            width = QFontMetrics(font).horizontalAdvance(mark.name) + 14
            chip = QRectF(tip.x() + 14, tip.y() + 24, width, 20)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(chip, 7, 7)
            painter.setPen(QColor("#12060c"))
            painter.drawText(chip, Qt.AlignmentFlag.AlignCenter, mark.name)
