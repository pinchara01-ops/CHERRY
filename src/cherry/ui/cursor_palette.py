from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from cherry.core.models import InteractionMode


class CursorPalette(QWidget):
    submitted = Signal(str, object)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("cursorPalette")
        self.setFixedSize(510, 132)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet(
            """
            #cursorPalette {
                background: #2a111d;
                border: 1px solid #ff6b8a;
                border-radius: 16px;
            }
            QLineEdit, QComboBox {
                background: #421829;
                color: #fff4ec;
                border: 1px solid #713047;
                border-radius: 8px;
                padding: 8px;
            }
            QPushButton {
                background: #dc3f68;
                color: #fff4ec;
                border: 0;
                border-radius: 8px;
                padding: 8px 14px;
                font-weight: 600;
            }
            QLabel { color: #ffd0da; }
            """
        )

        header = QHBoxLayout()
        brand = QLabel("CHERRY")
        brand.setStyleSheet("font-weight: 750; font-size: 15px; color: #fff4ec;")
        hint = QLabel("Ctrl+Alt+Space")
        hint.setStyleSheet("color: #ff9db2;")
        header.addWidget(brand)
        header.addStretch()
        header.addWidget(hint)

        self.prompt_input = QLineEdit()
        self.prompt_input.setPlaceholderText("Ask, get guided, or act in the current app...")
        self.prompt_input.returnPressed.connect(self._submit)

        action_row = QHBoxLayout()
        self.mode_input = QComboBox()
        for mode in InteractionMode:
            self.mode_input.addItem(mode.value.title(), mode)
        send_button = QPushButton("Send")
        send_button.clicked.connect(self._submit)
        action_row.addWidget(self.mode_input)
        action_row.addStretch()
        action_row.addWidget(send_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.addLayout(header)
        layout.addWidget(self.prompt_input)
        layout.addLayout(action_row)

    def summon(self) -> None:
        cursor_position = QCursor.pos()
        screen = QGuiApplication.screenAt(cursor_position) or QGuiApplication.primaryScreen()
        if not screen:
            return
        bounds = screen.availableGeometry()
        x = min(cursor_position.x() + 20, bounds.right() - self.width())
        y = min(cursor_position.y() + 20, bounds.bottom() - self.height())
        x = max(bounds.left(), x)
        y = max(bounds.top(), y)
        self.move(x, y)
        self.show()
        self.raise_()
        self.activateWindow()
        self.prompt_input.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def _submit(self) -> None:
        prompt = self.prompt_input.text().strip()
        if not prompt:
            return
        self.submitted.emit(prompt, InteractionMode(self.mode_input.currentData()))
        self.prompt_input.clear()
        self.hide()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)
