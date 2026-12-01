"""Frosted screen edges while the flow shield is up. Clicks pass straight through."""

from PySide6.QtCore import QPointF, QPropertyAnimation, QRectF, Qt
from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication, QLinearGradient, QPainter
from PySide6.QtWidgets import QWidget

from cherry.desktop.capture import exclude_from_capture

EDGE = 70


class FrostOverlay(QWidget):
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
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(1800)

    def present(self) -> None:
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if not screen:
            return
        self.setGeometry(screen.availableGeometry())
        self.setWindowOpacity(0.0)
        self.show()
        exclude_from_capture(int(self.winId()))
        self.raise_()
        self._fade.stop()
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.start()

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        width, height = self.width(), self.height()
        frost, clear = QColor(214, 232, 255, 150), QColor(214, 232, 255, 0)
        for box, start, end in (
            (QRectF(0, 0, width, EDGE), QPointF(0, 0), QPointF(0, EDGE)),
            (
                QRectF(0, height - EDGE, width, EDGE),
                QPointF(0, height),
                QPointF(0, height - EDGE),
            ),
            (QRectF(0, 0, EDGE, height), QPointF(0, 0), QPointF(EDGE, 0)),
            (
                QRectF(width - EDGE, 0, EDGE, height),
                QPointF(width, 0),
                QPointF(width - EDGE, 0),
            ),
        ):
            gradient = QLinearGradient(start, end)
            gradient.setColorAt(0, frost)
            gradient.setColorAt(1, clear)
            painter.fillRect(box, gradient)
        painter.setPen(QColor("#14304f"))
        painter.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        painter.drawText(
            QRectF(0, 4, width, 20), Qt.AlignmentFlag.AlignCenter, "Flow shield on"
        )
