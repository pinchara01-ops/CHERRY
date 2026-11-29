"""A small always-on-top button that stops CHERRY without taking focus."""

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import QPushButton

from cherry.desktop.capture import exclude_from_capture

BOTTOM_MARGIN = 24


class StopButton(QPushButton):
    def __init__(self) -> None:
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

    def summon(self) -> None:
        """Bottom centre of the screen the user's pointer is on."""

        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if screen:
            bounds = screen.availableGeometry()
            self.move(
                QPoint(
                    bounds.center().x() - self.width() // 2,
                    bounds.bottom() - self.height() - BOTTOM_MARGIN,
                )
            )
        self.show()
        exclude_from_capture(int(self.winId()))
        self.raise_()
