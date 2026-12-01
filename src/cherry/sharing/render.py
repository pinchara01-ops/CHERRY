"""Pictures of what CHERRY drew, for the study room."""

import base64

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPen, QRegion
from PySide6.QtWidgets import QWidget

from cherry.core.board import Board
from cherry.core.observation import Rect
from cherry.core.shapes import Shape, ShapeKind
from cherry.ui.whiteboard import PAPER, BoardCanvas

BOARD_WIDTH = 560
INK = QColor("#ff3d71")
INK_TEXT = QColor("#2a111d")
TITLE_HEIGHT = 40


def encode(image: QImage) -> str | None:
    if image.isNull():
        return None
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        return None
    return base64.b64encode(bytes(data)).decode("ascii")


def board_picture(board: Board) -> str | None:
    canvas = BoardCanvas()
    canvas.show_board(board, BOARD_WIDTH)
    canvas._animation.stop()
    canvas.progress = 1.0
    image = QImage(canvas.width(), canvas.height() + TITLE_HEIGHT, QImage.Format.Format_RGB32)
    image.fill(PAPER)
    painter = QPainter(image)
    painter.setPen(INK_TEXT)
    painter.setFont(QFont("Segoe UI", 13, QFont.Weight.DemiBold))
    painter.drawText(
        QRectF(12, 4, canvas.width() - 24, TITLE_HEIGHT - 4),
        Qt.AlignmentFlag.AlignCenter,
        board.title,
    )
    painter.end()
    # Only the diagram itself: the widget's own background would paint over the paper.
    canvas.render(
        image, QPoint(0, TITLE_HEIGHT), QRegion(), QWidget.RenderFlag.DrawChildren
    )
    return encode(image)


def screen_picture(
    data_url: str,
    area: Rect,
    shapes: tuple[Shape, ...],
    point: tuple[int, int, str] | None = None,
) -> str | None:
    """The observed window with CHERRY's marks drawn on it.

    Shapes and `point` are in screen pixels inside `area`.
    """

    try:
        picture = QImage.fromData(base64.b64decode(data_url.split(",", 1)[1]))
    except (ValueError, IndexError):
        return None
    if picture.isNull() or area.width <= 0 or area.height <= 0:
        return None
    picture = picture.convertToFormat(QImage.Format.Format_RGB32)
    sx, sy = picture.width() / area.width, picture.height() / area.height

    def place(x: int, y: int) -> QPointF:
        return QPointF((x - area.left) * sx, (y - area.top) * sy)

    painter = QPainter(picture)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    def label(anchor: QPointF, text: str) -> None:
        if not text:
            return
        font = QFont("Segoe UI", 10, QFont.Weight.Bold)
        metrics = QFontMetrics(font)
        chip = QRectF(
            max(2.0, anchor.x()),
            max(2.0, anchor.y() - metrics.height() - 12),
            metrics.horizontalAdvance(text) + 16,
            metrics.height() + 8,
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(INK)
        painter.drawRoundedRect(chip, 7, 7)
        painter.setPen(QColor("white"))
        painter.setFont(font)
        painter.drawText(chip, Qt.AlignmentFlag.AlignCenter, text)

    for shape in shapes:
        painter.setPen(QPen(INK, 3.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        box = QRectF(
            place(shape.bounds.left, shape.bounds.top),
            place(shape.bounds.right, shape.bounds.bottom),
        ).normalized()
        if shape.kind is ShapeKind.ARROW and shape.start and shape.end:
            start, end = place(*shape.start), place(*shape.end)
            painter.drawLine(start, end)
            painter.setBrush(INK)
            painter.drawEllipse(end, 6, 6)
            label(start, shape.label)
            continue
        if shape.kind is ShapeKind.CIRCLE:
            painter.drawEllipse(box)
        else:
            painter.drawRoundedRect(box, 8, 8)
        label(box.topLeft(), shape.label)
    if point:
        here = place(point[0], point[1])
        painter.setPen(QPen(INK, 3.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(here, 16, 16)
        label(here - QPointF(0, 16), point[2])
    painter.end()
    return encode(picture)
