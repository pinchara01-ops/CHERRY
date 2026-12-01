"""A small always-on-top button that stops CHERRY without taking focus."""

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import QPushButton

from cherry.desktop.capture import exclude_from_capture
from cherry.ui.movable import Mover, Positions

BOTTOM_MARGIN = 24


class StopButton(QPushButton):
    moved = Signal()

    def __init__(self, positions: Positions | None = None) -> None:
        super().__init__("■  Stop CHERRY")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            # Clicking must not pull focus away from the app CHERRY is working in.
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(
            "QPushButton { background: #dc3f68; color: #fff4ec; border: 2px solid #fff4ec;"
            " border-radius: 18px; font: 600 11pt 'Segoe UI'; padding: 0 18px; }"
            "QPushButton:hover { background: #a82346; }"
        )
        self.setFixedSize(180, 40)
        self.setToolTip("Drag me anywhere; CHERRY's captions follow.")
        self.mover = Mover(self, "stop", positions)

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        if self.isVisible():
            self.moved.emit()

    def home(self) -> QPoint | None:
        """Bottom centre of the screen the user's pointer is on."""

        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if not screen:
            return None
        bounds = screen.availableGeometry()
        return QPoint(
            bounds.center().x() - self.width() // 2,
            bounds.bottom() - self.height() - BOTTOM_MARGIN,
        )

    def summon(self) -> None:
        if not self.mover.restore() and (place := self.home()) is not None:
            self.move(place)
        self.show()
        exclude_from_capture(int(self.winId()))
        self.raise_()
