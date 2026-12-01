import asyncio
import os
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from cherry.core.models import ScreenPermission
from cherry.desktop.windows import ActiveWindow
from cherry.integrations.models import McpTransport
from cherry.integrations.registry import McpRegistry
from cherry.providers.registry import ProviderRegistry
from cherry.runtime.pipeline import TurnResult, TurnStatus
from cherry.ui import main_window
from cherry.ui.add_server_dialog import AddServerDialog
from cherry.ui.cursor_palette import CursorPalette
from cherry.ui.main_window import CherryMainWindow


class MemorySecretStore:
    def set(self, _identifier: str, _secret: str) -> None:
        pass

    def get(self, _identifier: str) -> str | None:
        return None

    def delete(self, _identifier: str) -> None:
        pass


def test_main_window_asks_before_acting_by_default(tmp_path: Path) -> None:
    app = QApplication.instance() or QApplication([])
    window = CherryMainWindow(
        McpRegistry(tmp_path / "mcp.json", MemorySecretStore()),
        ProviderRegistry(tmp_path / "providers.json", MemorySecretStore()),
    )
    app.processEvents()

    assert ScreenPermission(window.permission_input.currentData()) is ScreenPermission.ASK
    window.permission_input.setCurrentIndex(window.permission_input.findText("Never"))
    assert ScreenPermission(window.permission_input.currentData()) is ScreenPermission.NEVER


def test_cursor_palette_emits_only_the_request() -> None:
    app = QApplication.instance() or QApplication([])
    palette = CursorPalette()
    palette.prompt_input.setText("Help with this app")
    submitted: list[str] = []
    palette.submitted.connect(submitted.append)

    palette._submit()
    app.processEvents()

    assert submitted == ["Help with this app"]


def test_local_mcp_dialog_builds_a_stdio_config() -> None:
    app = QApplication.instance() or QApplication([])
    dialog = AddServerDialog()
    dialog.name_input.setText("Local tools")
    dialog.endpoint_input.setText("python")
    dialog.arguments_input.setText("server.py")
    dialog.transport_input.setCurrentIndex(0)
    app.processEvents()

    config = dialog.server_config()

    assert dialog.arguments_input.isEnabled()
    assert not dialog.token_input.isEnabled()
    assert config.transport is McpTransport.STDIO
    assert config.command == "python"
    assert config.args == ["server.py"]
    assert config.url is None


def test_active_application_ignores_cherry_owned_dialogs(
    tmp_path: Path, monkeypatch
) -> None:
    app = QApplication.instance() or QApplication([])
    window = CherryMainWindow(
        McpRegistry(tmp_path / "mcp.json", MemorySecretStore()),
        ProviderRegistry(tmp_path / "providers.json", MemorySecretStore()),
    )
    external = ActiveWindow(100, "Project", 999_999, "C:/Apps/Target.exe")
    cherry_dialog = ActiveWindow(200, "Model connection", os.getpid(), "C:/CHERRY.exe")
    window.active_window = external
    monkeypatch.setattr(main_window, "get_active_window", lambda: cherry_dialog)

    window._refresh_active_window()
    app.processEvents()

    assert window.active_window is external
    assert "Target.exe" in window.active_app_label.text()


def test_a_submitted_request_reaches_the_runtime(tmp_path: Path, monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    window = CherryMainWindow(
        McpRegistry(tmp_path / "mcp.json", MemorySecretStore()),
        ProviderRegistry(tmp_path / "providers.json", MemorySecretStore()),
    )
    received: list[tuple[str, ScreenPermission]] = []

    async def run(request: str, permission: ScreenPermission, stop, attached=()) -> TurnResult:
        received.append((request, permission))
        return TurnResult("Answered.")

    monkeypatch.setattr(window.runtime, "configuration_problem", lambda: None)
    monkeypatch.setattr(window.runtime, "run", run)

    window.desktop.last_external = None  # never move focus on the real desktop
    window.active_window_timer.stop()

    window.start_turn("hello", from_window=True)
    deadline = time.monotonic() + 5
    while window.agent_running and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)

    assert received == [("hello", ScreenPermission.ASK)]
    assert not window.agent_running
    assert window.response_view.toPlainText() == "Answered."
    window.hide()


def test_stop_button_ends_a_running_turn(tmp_path: Path, monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    window = CherryMainWindow(
        McpRegistry(tmp_path / "mcp.json", MemorySecretStore()),
        ProviderRegistry(tmp_path / "providers.json", MemorySecretStore()),
    )

    async def run(_request: str, _permission: ScreenPermission, stop, attached=()) -> TurnResult:
        while not stop.is_set():
            await asyncio.sleep(0.01)
        return TurnResult("Paused.", TurnStatus.PAUSED)

    monkeypatch.setattr(window.runtime, "configuration_problem", lambda: None)
    monkeypatch.setattr(window.runtime, "run", run)
    window.desktop.last_external = None  # never move focus on the real desktop
    window.active_window_timer.stop()

    window.start_turn("hello", from_window=True)
    assert window.stop_button.isVisible()
    window.stop_button.click()
    deadline = time.monotonic() + 5
    while window.agent_running and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)

    assert not window.agent_running
    assert not window.stop_button.isVisible()
    assert window.response_view.toPlainText() == "Paused."
    window.hide()
