from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter
from PySide6.QtWidgets import QWidget


class CursorCompanionOverlay(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._label = "CHERRY"
        self.setFixedSize(220, 58)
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
        target = point + QPoint(18, 18)
        screen = QGuiApplication.screenAt(point) or QGuiApplication.primaryScreen()
        if screen:
            bounds = screen.availableGeometry()
            if target.x() + self.width() > bounds.right():
                target.setX(point.x() - self.width() - 18)
            if target.y() + self.height() > bounds.bottom():
                target.setY(point.y() - self.height() - 18)
        self._animation.stop()
        self._animation.setStartValue(self.pos())
        self._animation.setEndValue(target)
        self.show()
        self.raise_()
        self._animation.start()
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        bubble = self.rect().adjusted(2, 2, -2, -2)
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

