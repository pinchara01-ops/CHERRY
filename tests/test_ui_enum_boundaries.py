import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from cherry.core.models import InteractionMode
from cherry.desktop.windows import ActiveWindow
from cherry.integrations.models import McpTransport
from cherry.integrations.registry import McpRegistry
from cherry.providers.registry import ProviderRegistry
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


def test_main_window_normalizes_selected_mode(tmp_path: Path) -> None:
    app = QApplication.instance() or QApplication([])
    window = CherryMainWindow(
        McpRegistry(tmp_path / "mcp.json", MemorySecretStore()),
        ProviderRegistry(tmp_path / "providers.json", MemorySecretStore()),
    )
    window.mode_input.setCurrentIndex(window.mode_input.findText("Guide"))
    app.processEvents()

    assert window._selected_mode() is InteractionMode.GUIDE


def test_auto_mode_is_the_default_in_both_entry_points(tmp_path: Path) -> None:
    app = QApplication.instance() or QApplication([])
    window = CherryMainWindow(
        McpRegistry(tmp_path / "mcp.json", MemorySecretStore()),
        ProviderRegistry(tmp_path / "providers.json", MemorySecretStore()),
    )
    palette = CursorPalette()
    app.processEvents()

    assert window._selected_mode() is InteractionMode.AUTO
    assert InteractionMode(palette.mode_input.currentData()) is InteractionMode.AUTO


def test_cursor_palette_emits_an_interaction_mode() -> None:
    app = QApplication.instance() or QApplication([])
    palette = CursorPalette()
    palette.prompt_input.setText("Help with this app")
    palette.mode_input.setCurrentIndex(palette.mode_input.findText("Act"))
    submitted: list[tuple[str, InteractionMode]] = []
    palette.submitted.connect(lambda prompt, mode: submitted.append((prompt, mode)))

    palette._submit()
    app.processEvents()

    assert submitted[0][0] == "Help with this app"
    assert submitted[0][1] is InteractionMode.ACT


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
