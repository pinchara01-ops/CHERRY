import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from cherry.integrations.registry import McpRegistry
from cherry.providers.models import ModelProviderConfig, ProviderKind
from cherry.providers.registry import ProviderRegistry
from cherry.ui.add_provider_dialog import AddProviderDialog
from cherry.ui.main_window import CherryMainWindow


class MemorySecretStore:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def set(self, provider_id: str, secret: str) -> None:
        self.values[provider_id] = secret

    def get(self, provider_id: str) -> str | None:
        return self.values.get(provider_id)

    def delete(self, provider_id: str) -> None:
        self.values.pop(provider_id, None)


def _provider(
    identifier: str,
    name: str,
    kind: ProviderKind,
    model: str,
) -> ModelProviderConfig:
    base_url = (
        "http://127.0.0.1:11434"
        if kind == ProviderKind.OLLAMA
        else "https://api.openai.com/v1"
    )
    return ModelProviderConfig(
        id=identifier,
        name=name,
        kind=kind,
        model=model,
        base_url=base_url,
    )


def test_selecting_models_table_row_changes_active_companion_model(tmp_path: Path) -> None:
    app = QApplication.instance() or QApplication([])
    providers = ProviderRegistry(tmp_path / "providers.json", MemorySecretStore())
    providers.upsert(
        _provider("openai", "OpenAI", ProviderKind.OPENAI, "gpt-test"),
        "secret",
    )
    providers.upsert(_provider("ollama", "Ollama", ProviderKind.OLLAMA, "qwen3"))
    window = CherryMainWindow(McpRegistry(tmp_path / "mcp.json"), providers)

    openai_row = next(
        row
        for row in range(window.provider_table.rowCount())
        if window.provider_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        == "openai"
    )
    window.provider_table.selectRow(openai_row)
    app.processEvents()

    assert window.provider_input.currentData() == "openai"


def test_active_model_selection_survives_registry_reload(tmp_path: Path) -> None:
    path = tmp_path / "providers.json"
    registry = ProviderRegistry(path, MemorySecretStore())
    registry.upsert(_provider("ollama", "Ollama", ProviderKind.OLLAMA, "qwen3"))
    registry.upsert(
        _provider("openai", "OpenAI", ProviderKind.OPENAI, "gpt-test"),
        "secret",
    )

    registry.set_active_provider("openai")
    reloaded = ProviderRegistry(path, MemorySecretStore())

    assert reloaded.active_provider_id == "openai"

    app = QApplication.instance() or QApplication([])
    window = CherryMainWindow(McpRegistry(tmp_path / "mcp.json"), reloaded)
    app.processEvents()

    assert window.provider_input.currentData() == "openai"


def test_ollama_can_be_saved_without_an_api_key(monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    dialog = AddProviderDialog()
    dialog.kind_input.setCurrentIndex(2)
    app.processEvents()
    warnings: list[str] = []
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        lambda _parent, _title, message: warnings.append(message),
    )

    dialog._validate_and_accept()

    assert dialog.api_key_input.isHidden()
    assert dialog.provider_link.text() == "Download Ollama"
    assert warnings == []
    assert dialog.result() == QDialog.DialogCode.Accepted
