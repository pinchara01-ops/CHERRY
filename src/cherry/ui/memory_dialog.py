"""Show what CHERRY remembers, and let the user delete it."""

from datetime import datetime

from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from cherry.runtime.memory import ConversationMemory, describe_day


class MemoryDialog(QDialog):
    def __init__(self, memory: ConversationMemory, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.memory = memory
        self.setWindowTitle("What CHERRY remembers")
        self.resize(620, 480)

        path = getattr(memory, "path", None)
        where = (
            f"Saved on this computer, unencrypted, in {path}. It is sent to your model "
            "provider with your requests."
            if path
            else "This memory is lost when CHERRY closes."
        )
        description = QLabel(where)
        description.setWordWrap(True)

        self.notes_list = QListWidget()
        self.tasks_list = QListWidget()

        remove_button = QPushButton("Remove selected note")
        remove_button.clicked.connect(self._remove_note)
        forget_button = QPushButton("Forget everything")
        forget_button.clicked.connect(self._forget_everything)
        close_button = QPushButton("Close")
        close_button.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.addWidget(remove_button)
        buttons.addWidget(forget_button)
        buttons.addStretch()
        buttons.addWidget(close_button)

        layout = QVBoxLayout(self)
        layout.addWidget(description)
        layout.addWidget(QLabel("Notes you asked CHERRY to keep"))
        layout.addWidget(self.notes_list)
        layout.addWidget(QLabel("Recent tasks"))
        layout.addWidget(self.tasks_list)
        layout.addLayout(buttons)
        self.refresh()

    def refresh(self) -> None:
        self.notes_list.clear()
        self.notes_list.addItems(self.memory.notes)
        self.tasks_list.clear()
        now = datetime.now()
        self.tasks_list.addItems(
            [
                f"{describe_day(entry.updated, now)}  ·  {entry.goal}  ({entry.status})"
                for entry in reversed(self.memory.journal)
            ]
        )

    def _remove_note(self) -> None:
        item = self.notes_list.currentItem()
        if item:
            self.memory.remove_note(item.text())
            self.refresh()

    def _forget_everything(self) -> None:
        answer = QMessageBox.question(
            self,
            "Forget everything",
            "Delete every note, task and conversation CHERRY has saved? This cannot be undone.",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.memory.forget_everything()
            self.refresh()
