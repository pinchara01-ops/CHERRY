import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtGui import QColor, QDesktopServices, QImage
from PySide6.QtWidgets import QApplication

from cherry.core.models import ScreenPermission
from cherry.desktop import stuck
from cherry.desktop.stuck import StuckDetector
from cherry.integrations.registry import McpRegistry
from cherry.providers.registry import ProviderRegistry
from cherry.runtime.context import system_prompt
from cherry.runtime.links import as_rich_text, find_links, means_yes, without_links
from cherry.runtime.pipeline import TurnResult
from cherry.runtime.preferences import Look, Personality, Preferences
from cherry.ui.companion import SIZE, Companion
from cherry.ui.main_window import CherryMainWindow
from cherry.ui.pill import CherryPill, PillState
from cherry.ui.sprites import load_character


def app() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_links_are_found_checked_and_escaped() -> None:
    text = "Go to https://example.com/a?b=1. <b>Not</b> javascript:alert(1)"

    assert find_links(text) == ["https://example.com/a?b=1"]
    rich = as_rich_text(text)
    assert '<a href="https://example.com/a?b=1"' in rich
    assert "&lt;b&gt;" in rich and 'href="javascript' not in rich
    assert without_links(text).startswith("Go to the link on screen")


@pytest.mark.parametrize(
    "url",
    [
        "https://bank.com@evil.example/login",
        "https://xn--pple-43d.com",
        "file:///C:/x",
        "http://localhost",
        "https://exаmple.com",  # a Cyrillic letter
    ],
)
def test_disguised_or_local_links_are_never_offered(url: str) -> None:
    assert find_links(f"see {url} now") == []


def test_yes_is_recognised_but_other_requests_are_not() -> None:
    assert means_yes("Yes, please!") and means_yes("open it")
    assert not means_yes("yes but how do I export?")


def test_personality_changes_tone_only() -> None:
    plain = system_prompt(ScreenPermission.ASK)
    playful = system_prompt(ScreenPermission.ASK, Preferences(Personality.PLAYFUL).style)

    assert Preferences().style == ""
    assert "playful" in playful and "nothing sexual" in playful
    assert "stay plain" in playful and playful.startswith(plain)


def test_preferences_survive_a_restart(tmp_path: Path) -> None:
    path = tmp_path / "preferences.json"
    first = Preferences.load(path)
    assert first.personality is Personality.PLAYFUL and first.offer_help
    first.look, first.offer_help = Look.PILL, False
    first.save()

    again = Preferences.load(path)
    assert again.look is Look.PILL and not again.offer_help


def picture(path: Path, colour: str, size: int = 64) -> None:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(QColor(colour))
    assert image.save(str(path))


def test_sprite_frames_load_in_order_and_missing_states_use_idle(tmp_path: Path) -> None:
    app()
    picture(tmp_path / "idle_02.png", "blue")
    picture(tmp_path / "idle_01.png", "red")
    picture(tmp_path / "speaking_01.png", "green")
    picture(tmp_path / "notes.png", "white")
    (tmp_path / "character.json").write_text('{"frames_per_second": 99}', "utf-8")

    character = load_character(tmp_path)

    assert {state: len(items) for state, items in character.frames.items()} == {
        "idle": 2,
        "speaking": 1,
    }
    assert character.frames_per_second == 30
    first = character.frame("thinking", 0).toImage().pixelColor(1, 1)
    assert first == QColor("red")


def test_companion_sits_in_the_corner_and_draws_every_state(tmp_path: Path) -> None:
    application = app()
    companion = Companion()
    companion.summon()
    screen = application.primaryScreen().availableGeometry()

    assert companion.width() == SIZE
    assert companion.geometry().right() > screen.center().x()
    assert companion.geometry().bottom() > screen.center().y()
    for state in PillState:
        companion.set_state(state)
        companion.grab()
    picture(tmp_path / "idle_01.png", "red", 200)
    companion.set_character(str(tmp_path))
    assert companion.grab().toImage().pixelColor(SIZE // 2, SIZE // 2) == QColor("red")
    companion.hide()


def test_stuck_offer_needs_a_quiet_stretch_and_then_waits() -> None:
    detector = StuckDetector()
    quiet = stuck.QUIET_FROM_SECONDS + 5

    assert not detector.update(1, "resolve.exe", quiet, False, 0)
    assert not detector.update(1, "resolve.exe", quiet, False, 30)
    assert not detector.update(1, "resolve.exe", 5, False, 100)  # still typing
    assert not detector.update(1, "resolve.exe", 900, False, 100)  # walked away
    assert not detector.update(1, "resolve.exe", quiet, True, 100)  # full screen
    assert detector.update(1, "resolve.exe", quiet, False, 100)
    assert not detector.update(1, "resolve.exe", quiet, False, 200)
    detector.declined(200)
    assert not detector.update(1, "resolve.exe", quiet, False, 200 + stuck.COOLDOWN_SECONDS)


def test_video_players_are_left_alone() -> None:
    detector = StuckDetector()
    detector.update(1, "vlc.exe", 60, False, 0)

    assert not detector.update(1, "VLC.exe", 60, False, 500)


class Secrets:
    def set(self, *_):
        pass

    def get(self, *_):
        return None

    def delete(self, *_):
        pass


def window_for(tmp_path: Path, preferences: Preferences | None = None) -> CherryMainWindow:
    window = CherryMainWindow(
        McpRegistry(tmp_path / "mcp.json", Secrets()),
        ProviderRegistry(tmp_path / "providers.json", Secrets()),
        preferences=preferences,
    )
    for timer in (
        window.active_window_timer,
        window.talk_timer,
        window.point_timer,
        window.stuck_timer,
    ):
        timer.stop()
    window.desktop.last_external = None
    return window


def test_a_link_opens_only_after_yes(tmp_path: Path, monkeypatch) -> None:
    application = app()
    window = window_for(tmp_path)
    opened: list[str] = []
    monkeypatch.setattr(
        QDesktopServices, "openUrl", lambda url: opened.append(url.toString()) or True
    )

    window._agent_finished(TurnResult("Get it at https://example.com/download."))
    application.processEvents()

    assert opened == []
    assert window.instructions.open_button.isVisible()
    assert "example.com" in window.instructions.question.text()
    window.start_turn("yes please", from_window=False)
    assert opened == ["https://example.com/download"]
    assert not window.instructions.open_button.isVisible()
    window.instructions.hide()


def test_companion_menu_shows_features_and_permissions(tmp_path: Path) -> None:
    app()
    window = window_for(tmp_path)

    menu = window.pill.build_menu()
    actions = {action.text(): action for action in menu.actions() if action.text()}

    for expected in ("Ask (type)", "Talk", "Memory", "Files", "Voice", "Character"):
        assert expected in actions
    actions["May act on screen (asks first)"].setChecked(False)
    assert ScreenPermission(window.permission_input.currentData()) is ScreenPermission.NEVER
    window.hide()


def test_switching_between_character_and_pill(tmp_path: Path) -> None:
    app()
    window = window_for(tmp_path)
    assert isinstance(window.pill, Companion)

    window.character_tab.look_input.setCurrentIndex(
        window.character_tab.look_input.findData(Look.PILL)
    )

    assert type(window.pill) is CherryPill
    window.hide()


def test_accepting_an_offer_starts_an_ordinary_turn(tmp_path: Path, monkeypatch) -> None:
    app()
    window = window_for(tmp_path, Preferences(Personality.PLAYFUL, True))
    started: list[str] = []
    monkeypatch.setattr(window, "start_turn", lambda text, **_: started.append(text))
    window.offer.offer("Want help?", window.pill.geometry().translated(QPoint(300, 300)))

    window.offer._accept()

    assert started and "stuck" in started[0]
    assert not window.offer.isVisible()
