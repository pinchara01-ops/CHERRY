import re

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from cherry.providers.models import ModelProviderConfig, ProviderKind

PROVIDER_DEFAULTS = {
    ProviderKind.OPENAI: {
        "name": "OpenAI",
        "model": "gpt-6.2-astra",
        "base_url": "https://api.openai.com/v1",
        "key_url": "https://platform.openai.com/api-keys",
    },
    ProviderKind.ANTHROPIC: {
        "name": "Anthropic",
        "model": "claude-opus-5-5",
        "base_url": "https://api.anthropic.com",
        "key_url": "https://console.anthropic.com/settings/keys",
    },
    ProviderKind.OLLAMA: {
        "name": "Local Ollama",
        "model": "qwen3",
        "base_url": "http://127.0.0.1:11434",
        "key_url": "https://ollama.com/download/windows",
    },
}


class AddProviderDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Connect a model")
        self.setMinimumWidth(540)

        self.kind_input = QComboBox()
        self.kind_input.addItem("OpenAI (API key)", ProviderKind.OPENAI)
        self.kind_input.addItem("Anthropic (API key)", ProviderKind.ANTHROPIC)
        self.kind_input.addItem("Ollama (runs locally)", ProviderKind.OLLAMA)
        self.name_input = QLineEdit()
        self.model_input = QLineEdit()
        self.base_url_input = QLineEdit()
        self.api_key_label = QLabel("API key")
        self.api_key_input = QLineEdit()
        self.api_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_input.setPlaceholderText("Stored securely in Windows Credential Manager")

        self.provider_link = QPushButton("Get API key")
        self.provider_link.clicked.connect(self._open_provider_page)

        form = QFormLayout()
        form.addRow("Provider", self.kind_input)
        form.addRow("Display name", self.name_input)
        form.addRow("Model", self.model_input)
        form.addRow("Endpoint", self.base_url_input)
        form.addRow(self.api_key_label, self.api_key_input)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Save
        )
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self._validate_and_accept)

        provider_actions = QHBoxLayout()
        provider_actions.addWidget(self.provider_link)
        provider_actions.addStretch()

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addLayout(provider_actions)
        layout.addWidget(buttons)

        self.kind_input.currentIndexChanged.connect(self._apply_defaults)
        self._apply_defaults()

    def _apply_defaults(self) -> None:
        kind = self.kind_input.currentData()
        defaults = PROVIDER_DEFAULTS[kind]
        self.name_input.setText(defaults["name"])
        self.model_input.setText(defaults["model"])
        self.base_url_input.setText(defaults["base_url"])
        is_local = kind is ProviderKind.OLLAMA
        self.api_key_label.setVisible(not is_local)
        self.api_key_input.setVisible(not is_local)
        self.provider_link.setText("Download Ollama" if is_local else "Get API key")

    def _open_provider_page(self) -> None:
        defaults = PROVIDER_DEFAULTS[self.kind_input.currentData()]
        QDesktopServices.openUrl(QUrl(defaults["key_url"]))

    def _validate_and_accept(self) -> None:
        kind = self.kind_input.currentData()
        required_text = [
            self.name_input.text().strip(),
            self.model_input.text().strip(),
            self.base_url_input.text().strip(),
        ]
        if not all(required_text):
            QMessageBox.warning(
                self,
                "Missing information",
                "Name, model, and endpoint are required.",
            )
            return
        if kind is not ProviderKind.OLLAMA and not self.api_key_input.text().strip():
            QMessageBox.warning(self, "Missing API key", "Enter an API key for this provider.")
            return
        try:
            self.provider_config()
        except ValueError as error:
            QMessageBox.warning(self, "Invalid provider", str(error))
            return
        self.accept()

    def provider_config(self) -> ModelProviderConfig:
        name = self.name_input.text().strip()
        kind = self.kind_input.currentData()
        identifier = re.sub(r"[^a-z0-9._-]+", "-", name.casefold()).strip("-")
        return ModelProviderConfig(
            id=identifier,
            name=name,
            kind=kind,
            model=self.model_input.text().strip(),
            base_url=self.base_url_input.text().strip().rstrip("/"),
        )

    def api_key(self) -> str | None:
        value = self.api_key_input.text().strip()
        return value or None
