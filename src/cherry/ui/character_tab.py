"""The Character tab: personality, help offers and the character's pictures."""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from cherry.runtime.preferences import Look, Personality, Preferences
from cherry.ui.sprites import STATES, load_character


class CharacterTab(QWidget):
    changed = Signal()

    def __init__(self, preferences: Preferences, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.preferences = preferences

        heading = QLabel("Character")
        heading.setStyleSheet("font-size: 24px; font-weight: 650;")

        self.personality_input = QComboBox()
        self.personality_input.addItem("Playful and a little charming", Personality.PLAYFUL)
        self.personality_input.addItem("Plain and to the point", Personality.PLAIN)
        self.look_input = QComboBox()
        self.look_input.addItem("Character in the bottom corner", Look.CHARACTER)
        self.look_input.addItem("Slim pill", Look.PILL)
        self.offer_input = QCheckBox("Offer help when I seem stuck")
        self.offer_input.setToolTip(
            "Uses only how long the window and keyboard have been quiet. Nothing is captured "
            "or sent unless you say yes."
        )
        folder_button = QPushButton("Choose character folder")
        folder_button.clicked.connect(self._choose_folder)
        clear_button = QPushButton("Use the built-in cherry")
        clear_button.clicked.connect(lambda: self._set_folder(""))
        folder_row = QHBoxLayout()
        folder_row.addWidget(folder_button)
        folder_row.addWidget(clear_button)
        folder_row.addStretch()

        form = QFormLayout()
        form.addRow("Personality", self.personality_input)
        form.addRow("Look", self.look_input)
        form.addRow("", self.offer_input)
        form.addRow("Pictures", folder_row)

        self.status = QLabel()
        self.status.setWordWrap(True)
        guide = QLabel(
            "Pictures: transparent PNG files named by state, one file per frame, for example "
            f"idle_01.png and idle_02.png. States: {', '.join(STATES)}. A missing state "
            "uses the idle frames."
        )
        guide.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addLayout(form)
        layout.addWidget(self.status)
        layout.addWidget(guide)
        layout.addStretch()

        self.personality_input.setCurrentIndex(
            self.personality_input.findData(preferences.personality)
        )
        self.look_input.setCurrentIndex(self.look_input.findData(preferences.look))
        self.offer_input.setChecked(preferences.offer_help)
        self.personality_input.currentIndexChanged.connect(self._apply)
        self.look_input.currentIndexChanged.connect(self._apply)
        self.offer_input.toggled.connect(self._apply)
        self._describe()

    def _describe(self) -> None:
        folder = self.preferences.character_folder
        if not folder:
            self.status.setText("Using the built-in cherry.")
            return
        from pathlib import Path

        found = load_character(Path(folder)).frames
        self.status.setText(
            f"{folder}\nFound: "
            + (", ".join(f"{state} ({len(items)})" for state, items in found.items()) or "none")
        )

    def _choose_folder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Choose the character pictures folder")
        if chosen:
            self._set_folder(chosen)

    def _set_folder(self, folder: str) -> None:
        self.preferences.character_folder = folder
        self._describe()
        self._apply()

    def _apply(self, *_ignored) -> None:
        self.preferences.personality = Personality(self.personality_input.currentData())
        self.preferences.look = Look(self.look_input.currentData())
        self.preferences.offer_help = self.offer_input.isChecked()
        self.preferences.save()
        self.changed.emit()
