"""The Files tab: which folders CHERRY may search and read."""

from pathlib import Path

from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from cherry.files.access import SharedFolders


class FilesTab(QWidget):
    def __init__(self, folders: SharedFolders, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.folders = folders

        heading = QLabel("Files")
        heading.setStyleSheet("font-size: 24px; font-weight: 650;")
        description = QLabel(
            "CHERRY sees only the window in front of you. Share a folder to let it search "
            "names and text in that folder and its subfolders without clicking through them. "
            "What it reads is sent to your model provider. Hidden items and files that look "
            "like keys or passwords are skipped. It cannot edit or delete through this. "
            "PDF and Office files can be found by name but not read."
        )
        description.setWordWrap(True)
        self.list = QListWidget()
        add_button = QPushButton("Share a folder")
        add_button.clicked.connect(self._choose)
        remove_button = QPushButton("Stop sharing")
        remove_button.clicked.connect(self._remove)
        buttons = QHBoxLayout()
        buttons.addWidget(add_button)
        buttons.addWidget(remove_button)
        buttons.addStretch()

        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addWidget(description)
        layout.addWidget(self.list)
        layout.addLayout(buttons)
        self.refresh()

    def refresh(self) -> None:
        self.list.clear()
        self.list.addItems([str(folder) for folder in self.folders.folders])

    def add(self, folder: Path) -> None:
        try:
            self.folders.add(folder)
        except ValueError as error:
            QMessageBox.warning(self, "Share a folder", str(error))
        self.refresh()

    def _choose(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Share a folder with CHERRY")
        if chosen:
            self.add(Path(chosen))

    def _remove(self) -> None:
        item = self.list.currentItem()
        if item:
            self.folders.remove(Path(item.text()))
            self.refresh()
