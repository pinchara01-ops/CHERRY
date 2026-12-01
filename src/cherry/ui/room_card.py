"""A movable card showing that the study room is open, with its link and a way out."""

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from cherry.desktop.capture import exclude_from_capture
from cherry.ui.movable import Mover, Positions


class RoomCard(QWidget):
    close_requested = Signal()
    ghosts_toggled = Signal(bool)
    explain_requested = Signal()

    def __init__(self, positions: Positions | None = None) -> None:
        super().__init__()
        self.setObjectName("room")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet(
            "#room { background: #2a111d; border: 2px solid #ff6b8a; }"
            "QLabel { color: #fff4ec; font: 9.5pt 'Segoe UI'; }"
            "#heading { color: #ffb3c4; font: 600 10pt 'Segoe UI'; }"
            "QPushButton { background: #dc3f68; color: #fff4ec; border: 0;"
            " border-radius: 7px; padding: 5px 10px; font: 600 9.5pt 'Segoe UI'; }"
            "#quiet { background: #421829; }"
        )
        heading = QLabel("Study room open: sharing CHERRY's drawings")
        heading.setObjectName("heading")
        self.link_label = QLabel()
        self.link_label.setWordWrap(True)
        copy = QPushButton("Copy link")
        copy.clicked.connect(self.copy)
        close = QPushButton("Close room")
        close.setObjectName("quiet")
        close.clicked.connect(self.close_requested)
        buttons = QHBoxLayout()
        buttons.addWidget(copy)
        buttons.addWidget(close)
        buttons.addStretch()
        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addWidget(self.link_label)
        layout.addLayout(buttons)
        self.ghost_button = QPushButton("Allow ghost hands (10 min)")
        self.ghost_button.setCheckable(True)
        self.ghost_button.setToolTip(
            "Classmates may show pointers and sketch on the shared picture. No clicks."
        )
        self.ghost_button.toggled.connect(self._ghosts)
        # The permission runs out by itself, and the button shows it.
        self.ghost_expiry = QTimer(self)
        self.ghost_expiry.setSingleShot(True)
        self.ghost_expiry.timeout.connect(lambda: self.ghost_button.setChecked(False))
        explain = QPushButton("Explain what they marked")
        explain.setObjectName("quiet")
        explain.clicked.connect(self.explain_requested)
        hands = QHBoxLayout()
        hands.addWidget(self.ghost_button)
        hands.addWidget(explain)
        hands.addStretch()
        layout.addLayout(hands)
        self.setFixedWidth(390)
        self.link = ""
        self.mover = Mover(self, "room", positions, (heading, self.link_label))

    def _ghosts(self, allowed: bool) -> None:
        self.ghost_button.setText(
            "Stop ghost hands" if allowed else "Allow ghost hands (10 min)"
        )
        if allowed:
            self.ghost_expiry.start(10 * 60 * 1000)
        else:
            self.ghost_expiry.stop()
        self.ghosts_toggled.emit(allowed)

    def copy(self) -> None:
        QApplication.clipboard().setText(self.link)

    def present(self, link: str) -> None:
        self.link = link
        # Breakable at the slashes, so the long secret wraps instead of widening the card.
        self.link_label.setText(link.replace("/", "/​"))
        self.adjustSize()
        screen = QGuiApplication.primaryScreen()
        if screen:
            area = screen.availableGeometry()
            self.move(QPoint(area.left() + 16, area.top() + 16))
        self.mover.restore()
        self.show()
        exclude_from_capture(int(self.winId()))
        self.raise_()
