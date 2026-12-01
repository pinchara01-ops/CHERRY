import asyncio
import json
import os
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import httpx2
import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QApplication

from cherry.desktop.overlay import CursorCompanionOverlay
from cherry.desktop.push_to_talk import (
    CTRL,
    LEFT_CTRL,
    RIGHT_CTRL,
    HoldToTalk,
    Shortcut,
    TalkEvent,
)
from cherry.integrations.registry import McpRegistry
from cherry.providers.elevenlabs import MAXIMUM_SPOKEN, ElevenLabs
from cherry.providers.registry import ProviderRegistry
from cherry.providers.voice_settings import SpeakReplies, VoiceSettings
from cherry.runtime.pipeline import ScreenPoint, TurnResult
from cherry.ui.instruction_panel import InstructionPanel, dock_position
from cherry.ui.main_window import CherryMainWindow
from cherry.ui.speaker import Speaker


class Keys:
    def __init__(self) -> None:
        self.down: set[int] = set()
        self.now = 0.0

    def talker(self, shortcut: Shortcut = Shortcut.BOTH_CTRL) -> HoldToTalk:
        return HoldToTalk(shortcut, lambda code: code in self.down, lambda: self.now)


def test_hold_starts_and_release_sends() -> None:
    keys = Keys()
    talk = keys.talker()

    keys.down = {LEFT_CTRL, CTRL}
    assert talk.poll() is None
    keys.down = {LEFT_CTRL, RIGHT_CTRL, CTRL}
    assert talk.poll() is TalkEvent.START
    keys.now = 1.5
    assert talk.poll() is None
    keys.down = {LEFT_CTRL, CTRL}
    assert talk.poll() is TalkEvent.SEND
    # Re-pressing before letting go of everything does not start again.
    keys.down = {LEFT_CTRL, RIGHT_CTRL, CTRL}
    assert talk.poll() is None


def test_a_tap_or_a_longer_shortcut_is_not_a_request() -> None:
    keys = Keys()
    talk = keys.talker(Shortcut.CTRL_ALT)
    keys.down = {CTRL, 0x12}
    talk.poll()
    keys.now = 0.1
    keys.down = set()
    assert talk.poll() is TalkEvent.CANCEL

    keys.down = {CTRL, 0x12}
    assert talk.poll() is TalkEvent.START
    keys.down = {CTRL, 0x12, 0x20}  # Ctrl+Alt+Space opens the palette
    assert talk.poll() is TalkEvent.CANCEL
    keys.down = {CTRL, 0x12}
    assert talk.poll() is None


def _client(handler) -> ElevenLabs:
    return ElevenLabs("secret-key", transport=httpx2.MockTransport(handler))


def test_transcription_falls_back_to_an_older_model(tmp_path: Path) -> None:
    audio = tmp_path / "request.wav"
    audio.write_bytes(b"RIFF")
    models = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.headers["xi-api-key"] == "secret-key"
        assert request.url.path == "/v1/speech-to-text"
        model = "scribe_v3" if b"scribe_v3" in request.content else "scribe_v2"
        models.append(model)
        if model == "scribe_v3":
            return httpx2.Response(400, json={"detail": "unknown model_id"})
        return httpx2.Response(200, json={"text": " open the file "})

    assert asyncio.run(_client(handler).transcribe(audio)) == "open the file"
    assert models == ["scribe_v3", "scribe_v2"]


def test_speech_and_voices_use_the_documented_requests() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/v2/voices":
            return httpx2.Response(200, json={"voices": [{"voice_id": "v1", "name": "Mia"}]})
        assert request.url.path == "/v1/text-to-speech/v1"
        assert request.url.params["output_format"] == "mp3_44100_128"
        body = json.loads(request.content)
        assert body["model_id"] == "eleven_flash_v2_5"
        assert len(body["text"]) <= MAXIMUM_SPOKEN + 3
        return httpx2.Response(200, content=b"mp3")

    client = _client(handler)

    assert asyncio.run(client.voices()) == [("v1", "Mia")]
    assert asyncio.run(client.speak("word " * 2000, "v1")) == b"mp3"


def test_a_refused_key_is_explained_without_repeating_it() -> None:
    client = _client(lambda _request: httpx2.Response(401, json={"detail": "no"}))

    with pytest.raises(RuntimeError) as error:
        asyncio.run(client.voices())

    assert "refused the API key" in str(error.value)
    assert "secret-key" not in str(error.value)


def test_voice_settings_keep_the_key_out_of_the_file(tmp_path: Path) -> None:
    path = tmp_path / "voice.json"
    settings = VoiceSettings(path)
    assert not settings.should_speak(True)
    settings.set_api_key("secret-key")
    settings.shortcut = Shortcut.CTRL_WIN
    settings.save()

    assert "secret-key" not in path.read_text(encoding="utf-8")
    assert VoiceSettings(path).shortcut is Shortcut.CTRL_WIN
    assert settings.should_speak(True) and not settings.should_speak(False)
    settings.speak = SpeakReplies.ALWAYS
    assert settings.should_speak(False)
    settings.speak = SpeakReplies.NEVER
    assert not settings.should_speak(True)


def test_stopping_discards_speech_that_arrives_late() -> None:
    app = QApplication.instance() or QApplication([])
    settings = VoiceSettings()
    settings.set_api_key("k")
    speaker = Speaker(settings)
    speaker.speaking = True
    old = speaker._generation

    speaker.stop()
    speaker._play(old, b"late audio")
    app.processEvents()

    assert not speaker.speaking and speaker._player is None


@pytest.mark.parametrize(
    "target", [QPoint(60, 140), QPoint(1450, 140), QPoint(60, 800), QPoint(1450, 800)]
)
def test_instructions_dock_away_from_the_target_and_its_menu(target: QPoint) -> None:
    area = QRect(0, 0, 1536, 864)

    corner = dock_position(area, (380, 300), target)
    panel = QRect(corner.x(), corner.y(), 380, 300)
    menu = QRect(target.x() - 40, target.y() - 20, 320, 320)

    assert area.contains(panel)
    assert not panel.intersects(menu)


def test_long_instructions_scroll() -> None:
    app = QApplication.instance() or QApplication([])
    panel = InstructionPanel()

    panel.present("New", "Click the button and then choose a folder. " * 60)
    app.processEvents()

    assert panel.height() <= 340
    assert panel.scroll.verticalScrollBar().maximum() > 0
    panel.hide()


def test_the_tag_sits_above_the_target() -> None:
    app = QApplication.instance() or QApplication([])
    overlay = CursorCompanionOverlay()

    overlay.tag(QPoint(500, 400), "New button")
    app.processEvents()

    assert overlay.geometry().bottom() < 400
    overlay.hide()


class Secrets:
    def set(self, *_):
        pass

    def get(self, *_):
        return None

    def delete(self, *_):
        pass


def _window(tmp_path: Path, voice: VoiceSettings | None = None) -> CherryMainWindow:
    window = CherryMainWindow(
        McpRegistry(tmp_path / "mcp.json", Secrets()),
        ProviderRegistry(tmp_path / "providers.json", Secrets()),
        voice=voice,
    )
    for timer in (window.active_window_timer, window.talk_timer, window.point_timer):
        timer.stop()
    window.desktop.last_external = None
    return window


def test_a_spoken_request_is_answered_aloud_with_a_tag_and_a_panel(
    tmp_path: Path, monkeypatch
) -> None:
    app = QApplication.instance() or QApplication([])
    voice = VoiceSettings()
    voice.set_api_key("k")
    window = _window(tmp_path, voice)
    said: list[str] = []
    monkeypatch.setattr(window.speaker, "say", said.append)
    window._spoken = True

    window._agent_finished(TurnResult("Click New.", point=ScreenPoint(500, 400, "New", 1)))
    app.processEvents()

    assert said == ["Click New."]
    assert window.instructions.isVisible()
    assert window.instructions.text.text() == "Click New."
    assert window.overlay.label == "New"
    assert window.point_watcher
    window.stop_cherry()
    assert not window.instructions.isVisible() and not window.overlay.isVisible()


def test_typed_requests_stay_silent_and_voice_stop_cancels(
    tmp_path: Path, monkeypatch
) -> None:
    app = QApplication.instance() or QApplication([])
    voice = VoiceSettings()
    voice.set_api_key("k")
    window = _window(tmp_path, voice)
    said: list[str] = []
    started: list[str] = []
    monkeypatch.setattr(window.speaker, "say", said.append)
    monkeypatch.setattr(window, "start_turn", lambda text, **_: started.append(text))

    window._agent_finished(TurnResult("Typed answer."))
    window._transcription_finished("Stop.")
    window._transcription_finished("How do I export?")
    deadline = time.monotonic() + 0.2
    while time.monotonic() < deadline:
        app.processEvents()

    assert said == []
    assert started == ["How do I export?"]
    window.hide()
