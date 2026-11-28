from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget


class CursorCompanionOverlay(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._label = "CHERRY"
        self._accent = QColor("#ff6b8a")
        self.setFixedSize(190, 86)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
        )

        self._animation = QPropertyAnimation(self, b"pos", self)
        self._animation.setDuration(420)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)

    def point_to(self, point: QPoint, label: str) -> None:
        self._label = label
        self._animation.stop()
        self._animation.setStartValue(self.pos())
        self._animation.setEndValue(point - QPoint(34, 34))
        self.show()
        self.raise_()
        self._animation.start()
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        painter.setPen(QPen(QColor(255, 255, 255, 220), 3))
        painter.setBrush(self._accent)
        painter.drawEllipse(12, 12, 38, 38)
        painter.drawLine(44, 44, 61, 61)

        bubble = self.rect().adjusted(58, 8, -4, -8)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(42, 17, 29, 235))
        painter.drawRoundedRect(bubble, 14, 14)

        painter.setPen(QColor("#fff6ef"))
        painter.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        painter.drawText(
            bubble.adjusted(12, 8, -10, -8),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self._label,
        )

