import re

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
)

from cherry.integrations.models import McpServerConfig, McpTransport


class AddServerDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add MCP server")
        self.setMinimumWidth(520)

        self.name_input = QLineEdit()
        self.transport_input = QComboBox()
        self.transport_input.addItem("Local command (stdio)", McpTransport.STDIO)
        self.transport_input.addItem("Remote URL (Streamable HTTP)", McpTransport.STREAMABLE_HTTP)
        self.endpoint_input = QLineEdit()
        self.endpoint_input.setPlaceholderText("python or https://example.com/mcp")
        self.arguments_input = QLineEdit()
        self.arguments_input.setPlaceholderText("Optional space-separated arguments")
        self.apps_input = QLineEdit()
        self.apps_input.setPlaceholderText("Optional: Resolve.exe, chrome.exe")
        self.token_input = QLineEdit()
        self.token_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_input.setPlaceholderText(
            "Optional bearer token; stored in Windows Credential Manager"
        )

        form = QFormLayout()
        form.addRow("Name", self.name_input)
        form.addRow("Connection", self.transport_input)
        form.addRow("Command or URL", self.endpoint_input)
        form.addRow("Arguments", self.arguments_input)
        form.addRow("Remote bearer token", self.token_input)
        form.addRow("Use when app is active", self.apps_input)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Save
        )
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self._validate_and_accept)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

        self.transport_input.currentIndexChanged.connect(self._update_transport_fields)
        self._update_transport_fields()

    def _update_transport_fields(self) -> None:
        is_local = McpTransport(self.transport_input.currentData()) is McpTransport.STDIO
        self.arguments_input.setEnabled(is_local)
        self.token_input.setEnabled(not is_local)

    def _validate_and_accept(self) -> None:
        if not self.name_input.text().strip() or not self.endpoint_input.text().strip():
            QMessageBox.warning(self, "Missing information", "Name and command/URL are required.")
            return
        try:
            self.server_config()
        except ValueError as error:
            QMessageBox.warning(self, "Invalid MCP server", str(error))
            return
        self.accept()

    def server_config(self) -> McpServerConfig:
        name = self.name_input.text().strip()
        server_id = re.sub(r"[^a-z0-9._-]+", "-", name.casefold()).strip("-")
        transport = McpTransport(self.transport_input.currentData())
        endpoint = self.endpoint_input.text().strip()
        app_matchers = [
            value.strip() for value in self.apps_input.text().split(",") if value.strip()
        ]

        if transport is McpTransport.STDIO:
            return McpServerConfig(
                id=server_id,
                name=name,
                transport=transport,
                command=endpoint,
                args=self.arguments_input.text().split(),
                app_matchers=app_matchers,
            )

        return McpServerConfig(
            id=server_id,
            name=name,
            transport=transport,
            url=endpoint,
            app_matchers=app_matchers,
        )

    def bearer_token(self) -> str | None:
        value = self.token_input.text().strip()
        return value or None

