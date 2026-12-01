"""A small "want a hand?" bubble beside the companion."""

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from cherry.desktop.capture import exclude_from_capture
from cherry.ui.movable import Mover, Positions


class OfferBubble(QWidget):
    accepted = Signal()
    declined = Signal()

    def __init__(
        self,
        positions: Positions | None = None,
        name: str = "offer",
        yes_text: str = "Yes, help me",
    ) -> None:
        super().__init__()
        self.setObjectName("offer")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet(
            "#offer { background: #2a111d; border: 2px solid #ff6b8a; }"
            "QLabel { color: #fff4ec; font: 10.5pt 'Segoe UI'; }"
            "QPushButton { background: #dc3f68; color: #fff4ec; border: 0;"
            " border-radius: 7px; padding: 6px 12px; font: 600 10pt 'Segoe UI'; }"
            "#quiet { background: #421829; }"
        )
        self.message = QLabel()
        self.message.setWordWrap(True)
        yes = QPushButton(yes_text)
        yes.clicked.connect(self._accept)
        no = QPushButton("Not now")
        no.setObjectName("quiet")
        no.clicked.connect(self._decline)
        buttons = QHBoxLayout()
        buttons.addWidget(yes)
        buttons.addWidget(no)
        layout = QVBoxLayout(self)
        layout.addWidget(self.message)
        layout.addLayout(buttons)
        self.setFixedWidth(280)
        self.mover = Mover(self, name, positions, (self.message,))

    def offer(self, message: str, beside: QRect) -> None:
        self.message.setText(message)
        self.adjustSize()
        screen = QGuiApplication.screenAt(beside.center()) or QGuiApplication.primaryScreen()
        position = QPoint(beside.left() - self.width() - 8, beside.bottom() - self.height())
        if screen:
            area = screen.availableGeometry()
            if position.x() < area.left():
                position.setX(beside.right() + 8)
            position.setY(max(area.top(), min(position.y(), area.bottom() - self.height())))
        self.move(position)
        self.mover.restore()
        self.show()
        exclude_from_capture(int(self.winId()))
        self.raise_()

    def _accept(self) -> None:
        self.hide()
        self.accepted.emit()

    def _decline(self) -> None:
        self.hide()
        self.declined.emit()
