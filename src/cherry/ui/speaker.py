"""Speak a reply aloud, and stop the moment the user wants quiet."""

import asyncio
import tempfile
import threading
import uuid
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

from cherry.providers.elevenlabs import ElevenLabs
from cherry.providers.voice_settings import VoiceSettings


class Speaker(QObject):
    speaking_changed = Signal(bool)
    failed = Signal(str)
    _ready = Signal(int, bytes)

    def __init__(
        self,
        settings: VoiceSettings,
        parent: QObject | None = None,
        client_factory: Callable[[str], ElevenLabs] = ElevenLabs,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.client_factory = client_factory
        self.speaking = False
        # Raised for every request or stop, so late audio from an old one is ignored.
        self._generation = 0
        self._player: QMediaPlayer | None = None
        self._output: QAudioOutput | None = None
        self._file: Path | None = None
        self._ready.connect(self._play)

    def say(self, text: str) -> None:
        self.stop()
        key = self.settings.api_key
        if not key or not text.strip():
            return
        self._set_speaking(True)
        threading.Thread(
            target=self._fetch, args=(self._generation, key, text), daemon=True
        ).start()

    def _fetch(self, generation: int, key: str, text: str) -> None:
        async def create() -> bytes:
            client = self.client_factory(key)
            if not self.settings.voice_id:
                voices = await client.voices()
                if not voices:
                    raise RuntimeError("Your ElevenLabs account has no voices to use.")
                self.settings.voice_id = voices[0][0]
                self.settings.save()
            return await client.speak(text, self.settings.voice_id)

        try:
            audio = asyncio.run(create())
        except Exception as error:
            if generation == self._generation:
                self.failed.emit(str(error) or type(error).__name__)
                self._ready.emit(generation, b"")
            return
        self._ready.emit(generation, audio)

    def _play(self, generation: int, audio: bytes) -> None:
        if generation != self._generation:
            return
        if not audio:
            self._set_speaking(False)
            return
        directory = Path(tempfile.gettempdir()) / "CHERRY" / "voice"
        directory.mkdir(parents=True, exist_ok=True)
        self._file = directory / f"reply-{uuid.uuid4().hex}.mp3"
        self._file.write_bytes(audio)
        if self._player is None:
            self._output = QAudioOutput(self)
            self._player = QMediaPlayer(self)
            self._player.setAudioOutput(self._output)
            self._player.mediaStatusChanged.connect(self._media_status)
        self._player.setSource(QUrl.fromLocalFile(str(self._file)))
        self._player.play()

    def _media_status(self, status: QMediaPlayer.MediaStatus) -> None:
        if status in (
            QMediaPlayer.MediaStatus.EndOfMedia,
            QMediaPlayer.MediaStatus.InvalidMedia,
        ):
            self._release()
            self._set_speaking(False)

    def stop(self) -> None:
        self._generation += 1
        if self._player:
            self._player.stop()
        self._release()
        self._set_speaking(False)

    def _release(self) -> None:
        if self._player:
            self._player.setSource(QUrl())
        if self._file:
            try:
                self._file.unlink(missing_ok=True)
            except OSError:
                pass  # Still held by the player; the temp folder is cleaned by Windows.
            self._file = None

    def _set_speaking(self, speaking: bool) -> None:
        if speaking != self.speaking:
            self.speaking = speaking
            self.speaking_changed.emit(speaking)
