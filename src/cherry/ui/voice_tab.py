"""The Voice tab: ElevenLabs key, voice, hold-to-talk keys and when to speak."""

import asyncio
import threading

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from cherry.desktop.push_to_talk import LABELS, Shortcut
from cherry.providers.elevenlabs import ElevenLabs
from cherry.providers.voice_settings import SpeakReplies, VoiceSettings

SPEAK_LABELS = {
    SpeakReplies.WHEN_SPOKEN_TO: "When I ask by voice",
    SpeakReplies.ALWAYS: "Always",
    SpeakReplies.NEVER: "Never",
}


class VoiceTab(QWidget):
    changed = Signal()
    test_requested = Signal(str)
    _voices_loaded = Signal(object, str)

    def __init__(self, settings: VoiceSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self._voices_loaded.connect(self._show_voices)

        heading = QLabel("Voice")
        heading.setStyleSheet("font-size: 24px; font-weight: 650;")
        description = QLabel(
            "Hold the shortcut, ask, and release. CHERRY answers aloud. Your recordings and "
            "the text it speaks are sent to ElevenLabs and billed to your account. The key "
            "is stored in Windows Credential Manager. Approving an action is still a click."
        )
        description.setWordWrap(True)

        self.key_input = QLineEdit()
        self.key_input.setEchoMode(QLineEdit.EchoMode.Password)
        save_button = QPushButton("Save and test key")
        save_button.clicked.connect(self._save_key)
        remove_button = QPushButton("Remove key")
        remove_button.clicked.connect(self._remove_key)
        key_row = QHBoxLayout()
        key_row.addWidget(self.key_input, 1)
        key_row.addWidget(save_button)
        key_row.addWidget(remove_button)

        self.voice_input = QComboBox()
        self.voice_input.currentIndexChanged.connect(self._voice_chosen)
        play_button = QPushButton("Play a sample")
        play_button.clicked.connect(
            lambda: self.test_requested.emit("Hi, I am CHERRY. I will talk you through it.")
        )
        voice_row = QHBoxLayout()
        voice_row.addWidget(self.voice_input, 1)
        voice_row.addWidget(play_button)

        self.shortcut_input = QComboBox()
        for shortcut in Shortcut:
            self.shortcut_input.addItem(LABELS[shortcut], shortcut)
        self.shortcut_input.setCurrentIndex(self.shortcut_input.findData(settings.shortcut))
        self.shortcut_input.currentIndexChanged.connect(self._preference_changed)

        self.speak_input = QComboBox()
        for choice in SpeakReplies:
            self.speak_input.addItem(SPEAK_LABELS[choice], choice)
        self.speak_input.setCurrentIndex(self.speak_input.findData(settings.speak))
        self.speak_input.currentIndexChanged.connect(self._preference_changed)

        form = QFormLayout()
        form.addRow("ElevenLabs API key", key_row)
        form.addRow("Voice", voice_row)
        form.addRow("Hold to talk", self.shortcut_input)
        form.addRow("Speak replies", self.speak_input)

        self.status = QLabel()
        self.status.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addWidget(description)
        layout.addLayout(form)
        layout.addWidget(self.status)
        layout.addStretch()
        self._describe_key()

    def _describe_key(self) -> None:
        saved = bool(self.settings.api_key)
        self.key_input.setPlaceholderText(
            "A key is saved. Paste another to replace it." if saved else "Paste your key here"
        )
        self.status.setText(
            "Voice is ready." if saved else "Add a key to talk to CHERRY and hear replies."
        )

    def _save_key(self) -> None:
        typed = self.key_input.text().strip()
        if typed:
            self.settings.set_api_key(typed)
            self.key_input.clear()
        self.load_voices()

    def _remove_key(self) -> None:
        self.settings.set_api_key("")
        self.voice_input.clear()
        self._describe_key()
        self.changed.emit()

    def load_voices(self) -> None:
        key = self.settings.api_key
        if not key:
            self._describe_key()
            return
        self.status.setText("Checking the key with ElevenLabs...")

        def fetch() -> None:
            try:
                voices = asyncio.run(ElevenLabs(key).voices())
            except Exception as error:
                self._voices_loaded.emit([], str(error) or type(error).__name__)
                return
            self._voices_loaded.emit(voices, "")

        threading.Thread(target=fetch, daemon=True).start()

    def _show_voices(self, voices: list, error: str) -> None:
        self._describe_key()
        if error:
            self.status.setText(error)
            return
        chosen = self.settings.voice_id
        self.voice_input.blockSignals(True)
        self.voice_input.clear()
        for voice_id, name in voices:
            self.voice_input.addItem(name, voice_id)
        index = max(0, self.voice_input.findData(chosen))
        self.voice_input.setCurrentIndex(index)
        self.voice_input.blockSignals(False)
        self._voice_chosen()
        self.status.setText(f"Key accepted. {len(voices)} voice(s) available.")
        self.changed.emit()

    def _voice_chosen(self) -> None:
        voice_id = self.voice_input.currentData()
        if voice_id:
            self.settings.voice_id = voice_id
            self.settings.save()

    def _preference_changed(self) -> None:
        self.settings.shortcut = Shortcut(self.shortcut_input.currentData())
        self.settings.speak = SpeakReplies(self.speak_input.currentData())
        self.settings.save()
        self.changed.emit()
