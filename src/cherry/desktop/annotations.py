"""Highlights, circles and arrows drawn over the app, click-through and animated."""

from math import atan2, cos, pi, sin

from PySide6.QtCore import QEasingCurve, QPointF, QRect, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from cherry.core.observation import Rect
from cherry.core.shapes import Shape, ShapeKind
from cherry.desktop.capture import exclude_from_capture
from cherry.desktop.overlay import to_logical

INK = QColor("#ff3d71")
HALO = QColor(255, 61, 113, 70)
PADDING = 5
DRAW_MILLISECONDS = 550


class AnnotationOverlay(QWidget):
    """One transparent window covering just the area being drawn on."""

    def __init__(self) -> None:
        super().__init__()
        self._shapes: list[tuple[Shape, QRectF, QPointF | None, QPointF | None]] = []
        self._progress = 1.0
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
        )
        self._animation = QVariantAnimation(self)
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(1.0)
        self._animation.setDuration(DRAW_MILLISECONDS)
        self._animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._animation.valueChanged.connect(self._advance)

    @property
    def shape_count(self) -> int:
        return len(self._shapes)

    def draw(self, shapes: tuple[Shape, ...], area: Rect) -> None:
        """`area` and the shapes are in physical screen pixels."""

        if not shapes:
            self.clear()
            return
        top_left = to_logical(area.left, area.top)
        bottom_right = to_logical(area.right - 1, area.bottom - 1)
        self.setGeometry(QRect(top_left, bottom_right))
        origin = QPointF(top_left)

        def local(x: int, y: int) -> QPointF:
            return QPointF(to_logical(x, y)) - origin

        self._shapes = []
        for shape in shapes:
            box = QRectF(
                local(shape.bounds.left, shape.bounds.top),
                local(shape.bounds.right, shape.bounds.bottom),
            ).normalized()
            start = local(*shape.start) if shape.start else None
            end = local(*shape.end) if shape.end else None
            self._shapes.append((shape, box, start, end))
        self.show()
        exclude_from_capture(int(self.winId()))
        self.raise_()
        self._animation.stop()
        self._animation.start()

    def clear(self) -> None:
        self._animation.stop()
        self._shapes = []
        self.hide()

    def _advance(self, value) -> None:
        self._progress = float(value)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        count = len(self._shapes)
        for index, (shape, box, start, end) in enumerate(self._shapes):
            # Shapes appear one after another, like someone drawing them.
            progress = min(1.0, max(0.0, self._progress * count - index))
            if progress <= 0:
                continue
            if shape.kind is ShapeKind.ARROW and start and end:
                self._paint_arrow(painter, start, end, progress)
                anchor = start
            else:
                framed = box.adjusted(-PADDING, -PADDING, PADDING, PADDING)
                self._paint_outline(painter, shape.kind, framed, progress)
                anchor = framed.topLeft()
            if progress >= 1.0:
                number = f"{index + 1}  " if count > 1 else ""
                self._paint_label(painter, anchor, f"{number}{shape.label}".strip())

    def _paint_outline(
        self, painter: QPainter, kind: ShapeKind, box: QRectF, progress: float
    ) -> None:
        path = QPainterPath()
        if kind is ShapeKind.CIRCLE:
            path.addEllipse(box)
        else:
            path.addRoundedRect(box, 8, 8)
        partial = QPainterPath(path.pointAtPercent(0))
        steps = max(2, int(80 * progress))
        for step in range(1, steps + 1):
            partial.lineTo(path.pointAtPercent(min(1.0, progress * step / steps)))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for pen in (QPen(HALO, 10), QPen(INK, 3.5)):
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.drawPath(partial)

    def _paint_arrow(
        self, painter: QPainter, start: QPointF, end: QPointF, progress: float
    ) -> None:
        tip = start + (end - start) * progress
        for pen in (QPen(HALO, 11), QPen(INK, 4)):
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawLine(start, tip)
        angle = atan2(tip.y() - start.y(), tip.x() - start.x())
        wings = [
            tip - QPointF(cos(angle + side) * 16, sin(angle + side) * 16)
            for side in (-pi / 7, pi / 7)
        ]
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(INK)
        painter.drawPolygon(QPolygonF([tip, *wings]))

    def _paint_label(self, painter: QPainter, anchor: QPointF, text: str) -> None:
        if not text:
            return
        font = QFont("Segoe UI", 10, QFont.Weight.Bold)
        metrics = QFontMetrics(font)
        width = metrics.horizontalAdvance(text) + 18
        height = metrics.height() + 8
        x = min(max(2.0, anchor.x()), max(2.0, self.width() - width - 2.0))
        y = anchor.y() - height - 4
        if y < 2:
            y = anchor.y() + 6
        chip = QRectF(x, y, width, height)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(INK)
        painter.drawRoundedRect(chip, 8, 8)
        painter.setPen(QColor("#ffffff"))
        painter.setFont(font)
        painter.drawText(chip, Qt.AlignmentFlag.AlignCenter, text)
