from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter
from PySide6.QtWidgets import QWidget

from cherry.desktop.capture import exclude_from_capture

MAXIMUM_LABEL = 420
MAXIMUM_CAPTION = 700
MAXIMUM_TAG = 48


def to_logical(x: int, y: int) -> QPoint:
    """Convert physical screen pixels (Windows input) to Qt's scaled coordinates.

    On Windows, Qt keeps each screen's native top-left and scales only its size.
    """

    for screen in QGuiApplication.screens():
        geometry = screen.geometry()
        ratio = screen.devicePixelRatio()
        offset_x = x - geometry.x()
        offset_y = y - geometry.y()
        if 0 <= offset_x < geometry.width() * ratio and 0 <= offset_y < geometry.height() * ratio:
            return QPoint(
                geometry.x() + round(offset_x / ratio),
                geometry.y() + round(offset_y / ratio),
            )
    return QPoint(x, y)


class CursorCompanionOverlay(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._label = "CHERRY"
        self._font = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
        self.setFixedSize(220, 58)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
        )

        self._animation = QPropertyAnimation(self, b"pos", self)
        self._animation.setDuration(420)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _fit(self, label: str, maximum_text: int, text_width: int) -> None:
        if len(label) > maximum_text:
            label = label[: maximum_text - 3].rstrip() + "..."
        self._label = label
        text_bounds = QFontMetrics(self._font).boundingRect(
            QRect(0, 0, text_width, 1000),
            int(Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap),
            label,
        )
        self.setFixedSize(
            min(text_width + 44, max(180, text_bounds.width() + 28)),
            max(58, text_bounds.height() + 24),
        )

    def caption(self, bottom_centre: QPoint, text: str) -> None:
        """A wide caption out of the way of whatever is being drawn on."""

        self._fit(text, MAXIMUM_CAPTION, 620)
        self._animation.stop()
        left = bottom_centre.x() - self.width() // 2
        top = bottom_centre.y() - self.height()
        screen = QGuiApplication.screenAt(bottom_centre) or QGuiApplication.primaryScreen()
        if screen:
            bounds = screen.availableGeometry()
            if top < bounds.top():
                top = bottom_centre.y() + 64  # no room above, so go underneath
            left = max(bounds.left(), min(left, bounds.right() - self.width()))
        self.move(left, top)
        self.show()
        exclude_from_capture(int(self.winId()))
        self.raise_()
        self.update()

    def point_to(self, point: QPoint, label: str) -> None:
        self._fit(label, MAXIMUM_LABEL, 336)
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
        exclude_from_capture(int(self.winId()))
        self.raise_()
        self._animation.start()
        self.update()

    def tag(self, point: QPoint, label: str) -> None:
        """A short name above the target: menus open below and beside what is clicked."""

        self._fit(label, MAXIMUM_TAG, 220)
        self.setFixedSize(self.width(), max(34, self.height() - 22))
        screen = QGuiApplication.screenAt(point) or QGuiApplication.primaryScreen()
        target = QPoint(point.x() - self.width() // 2, point.y() - self.height() - 26)
        if screen:
            bounds = screen.availableGeometry()
            if target.y() < bounds.top():
                # No room above, so sit to the side at the same height.
                beside = point.x() - self.width() - 30
                if beside < bounds.left():
                    beside = point.x() + 30
                target = QPoint(beside, max(bounds.top(), point.y() - self.height() // 2))
            target.setX(max(bounds.left(), min(target.x(), bounds.right() - self.width())))
        self._animation.stop()
        self.move(target)
        self.show()
        exclude_from_capture(int(self.winId()))
        self.raise_()
        self.update()

    @property
    def label(self) -> str:
        return self._label

    def paintEvent(self, event) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        bubble = self.rect().adjusted(2, 2, -2, -2)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(42, 17, 29, 235))
        painter.drawRoundedRect(bubble, 14, 14)

        painter.setPen(QColor("#fff6ef"))
        painter.setFont(self._font)
        painter.drawText(
            bubble.adjusted(12, 8, -10, -8),
            Qt.AlignmentFlag.AlignVCenter
            | Qt.AlignmentFlag.AlignLeft
            | Qt.TextFlag.TextWordWrap,
            self._label,
        )
