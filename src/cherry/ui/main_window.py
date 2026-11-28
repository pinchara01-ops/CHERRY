import asyncio
import threading

from PySide6.QtCore import QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from cherry.core.models import InteractionMode
from cherry.desktop.overlay import CursorCompanionOverlay
from cherry.desktop.windows import ActiveWindow, get_active_window
from cherry.integrations.client import McpProbeResult, probe_server_safely
from cherry.integrations.registry import McpRegistry
from cherry.providers.models import ProviderKind
from cherry.providers.registry import ProviderRegistry
from cherry.ui.add_provider_dialog import AddProviderDialog
from cherry.ui.add_server_dialog import AddServerDialog
from cherry.ui.cursor_palette import CursorPalette


class ProbeSignals(QObject):
    finished = Signal(object)


class CherryMainWindow(QMainWindow):
    def __init__(
        self,
        registry: McpRegistry,
        provider_registry: ProviderRegistry | None = None,
    ) -> None:
        super().__init__()
        self.registry = registry
        self.provider_registry = provider_registry or ProviderRegistry()
        self.overlay = CursorCompanionOverlay()
        self.cursor_palette = CursorPalette()
        self.cursor_palette.submitted.connect(self._receive_cursor_prompt)
        self.active_window: ActiveWindow | None = None
        self.probe_results: dict[str, McpProbeResult] = {}
        self.probe_signals = ProbeSignals(self)
        self.probe_signals.finished.connect(self._probe_finished)

        self.setWindowTitle("CHERRY")
        self.resize(920, 620)
        self._apply_palette()

        tabs = QTabWidget()
        tabs.addTab(self._build_companion_tab(), "Companion")
        tabs.addTab(self._build_models_tab(), "Models")
        tabs.addTab(self._build_mcp_tab(), "MCP Hub")
        self.setCentralWidget(tabs)

        self.active_window_timer = QTimer(self)
        self.active_window_timer.timeout.connect(self._refresh_active_window)
        self.active_window_timer.start(750)
        self._refresh_active_window()
        self._refresh_provider_table()
        self._refresh_server_table()

    def _apply_palette(self) -> None:
        palette = QPalette()
        palette.setColor(QPalette.ColorRole.Window, QColor("#230d18"))
        palette.setColor(QPalette.ColorRole.Base, QColor("#351221"))
        palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#421829"))
        palette.setColor(QPalette.ColorRole.Text, QColor("#fff4ec"))
        palette.setColor(QPalette.ColorRole.WindowText, QColor("#fff4ec"))
        palette.setColor(QPalette.ColorRole.Button, QColor("#7c1f3c"))
        palette.setColor(QPalette.ColorRole.ButtonText, QColor("#fff4ec"))
        palette.setColor(QPalette.ColorRole.Highlight, QColor("#dc3f68"))
        self.setPalette(palette)

    def _build_companion_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        title = QLabel("CHERRY")
        title.setStyleSheet("font-size: 30px; font-weight: 700; color: #fff4ec;")
        subtitle = QLabel("A cursor-side agent for everyday work")
        subtitle.setStyleSheet("font-size: 15px; color: #ff9db2;")

        self.active_app_label = QLabel("Active application: detecting...")
        self.active_app_label.setStyleSheet(
            "padding: 12px; background: #421829; border-radius: 8px;"
        )

        mode_row = QHBoxLayout()
        mode_label = QLabel("Mode")
        self.mode_input = QComboBox()
        for mode in InteractionMode:
            self.mode_input.addItem(mode.value.title(), mode)
        mode_row.addWidget(mode_label)
        mode_row.addWidget(self.mode_input)
        mode_row.addStretch()

        self.prompt_input = QTextEdit()
        self.prompt_input.setPlaceholderText(
            "Ask about the active application, request visual guidance, or propose an action..."
        )
        self.prompt_input.setMaximumHeight(150)

        action_row = QHBoxLayout()
        test_cursor_button = QPushButton("Test cursor companion")
        test_cursor_button.clicked.connect(self._show_cursor_demo)
        inspect_button = QPushButton("Inspect available MCPs")
        inspect_button.clicked.connect(self._show_matching_servers)
        action_row.addWidget(test_cursor_button)
        action_row.addWidget(inspect_button)
        action_row.addStretch()

        self.status_label = QLabel(
            "Desktop shell ready. Live model and MCP sessions are the next milestone."
        )
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("padding: 12px; color: #ffd0da;")

        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addSpacing(14)
        layout.addWidget(self.active_app_label)
        layout.addLayout(mode_row)
        layout.addWidget(self.prompt_input)
        layout.addLayout(action_row)
        layout.addWidget(self.status_label)
        layout.addStretch()
        return page

    def _build_mcp_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        heading = QLabel("MCP Hub")
        heading.setStyleSheet("font-size: 24px; font-weight: 650;")
        description = QLabel(
            "Connect local stdio servers or remote Streamable HTTP servers. "
            "Custom local servers run with your Windows account permissions."
        )
        description.setWordWrap(True)

        self.server_table = QTableWidget(0, 6)
        self.server_table.setHorizontalHeaderLabels(
            ["Enabled", "Name", "Transport", "Applications", "Trust", "Status"]
        )
        self.server_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self.server_table.horizontalHeader().setSectionResizeMode(
            3, QHeaderView.ResizeMode.Stretch
        )
        self.server_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.server_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)

        buttons = QHBoxLayout()
        add_button = QPushButton("Add MCP server")
        add_button.clicked.connect(self._add_server)
        toggle_button = QPushButton("Enable / disable")
        toggle_button.clicked.connect(self._toggle_selected_server)
        self.test_server_button = QPushButton("Test connection")
        self.test_server_button.clicked.connect(self._test_selected_server)
        remove_button = QPushButton("Remove")
        remove_button.clicked.connect(self._remove_selected_server)
        buttons.addWidget(add_button)
        buttons.addWidget(toggle_button)
        buttons.addWidget(self.test_server_button)
        buttons.addWidget(remove_button)
        buttons.addStretch()

        layout.addWidget(heading)
        layout.addWidget(description)
        layout.addWidget(self.server_table)
        layout.addLayout(buttons)
        return page

    def _build_models_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        heading = QLabel("Models")
        heading.setStyleSheet("font-size: 24px; font-weight: 650;")
        description = QLabel(
            "Use a cloud model with your own API key, or run a local model through Ollama. "
            "Cloud keys are stored in Windows Credential Manager, never in CHERRY's JSON files."
        )
        description.setWordWrap(True)

        self.provider_table = QTableWidget(0, 4)
        self.provider_table.setHorizontalHeaderLabels(
            ["Provider", "Model", "Endpoint", "Credentials"]
        )
        self.provider_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        self.provider_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.Stretch
        )
        self.provider_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.provider_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)

        buttons = QHBoxLayout()
        add_button = QPushButton("Connect model")
        add_button.clicked.connect(self._add_provider)
        remove_button = QPushButton("Remove")
        remove_button.clicked.connect(self._remove_selected_provider)
        buttons.addWidget(add_button)
        buttons.addWidget(remove_button)
        buttons.addStretch()

        layout.addWidget(heading)
        layout.addWidget(description)
        layout.addWidget(self.provider_table)
        layout.addLayout(buttons)
        return page

    def _refresh_active_window(self) -> None:
        active_window = get_active_window()
        if active_window and active_window.handle != int(self.winId()):
            self.active_window = active_window
        if not self.active_window:
            self.active_app_label.setText("Active application: unavailable")
            return
        title = self.active_window.title or "Untitled window"
        self.active_app_label.setText(
            f"Active application: {self.active_window.executable_name}\n{title}"
        )

    def _show_cursor_demo(self) -> None:
        screen = self.screen() or self.windowHandle().screen()
        if not screen:
            return
        center = screen.availableGeometry().center()
        self.overlay.point_to(QPoint(center.x(), center.y()), "CHERRY can point here")

    def summon_cursor_palette(self) -> None:
        self._refresh_active_window()
        self.cursor_palette.summon()

    def _receive_cursor_prompt(self, prompt: str, mode: InteractionMode) -> None:
        self.prompt_input.setPlainText(prompt)
        self.mode_input.setCurrentIndex(self.mode_input.findData(mode))
        active_app = self.active_window.executable_name if self.active_window else "current app"
        self.status_label.setText(
            f"Captured a {mode.value.title()} request for {active_app}. "
            "Model execution will be connected in the next milestone."
        )
        if mode is InteractionMode.GUIDE:
            self.overlay.point_to(QPoint(self.x(), self.y()), "CHERRY is ready to guide")
        self.show()
        self.raise_()
        self.activateWindow()

    def _show_matching_servers(self) -> None:
        if not self.active_window:
            QMessageBox.information(self, "MCP routing", "No active application was detected.")
            return
        servers = self.registry.matching_servers(self.active_window.executable_name)
        if not servers:
            message = "No app-specific MCP is configured. CHERRY would use Desktop MCP fallback."
        else:
            names = ", ".join(server.name for server in servers)
            message = f"CHERRY would activate: {names}"
        QMessageBox.information(self, "MCP routing", message)

    def _add_server(self) -> None:
        dialog = AddServerDialog(self)
        if dialog.exec():
            self.registry.upsert(dialog.server_config())
            self._refresh_server_table()

    def _add_provider(self) -> None:
        dialog = AddProviderDialog(self)
        if dialog.exec():
            self.provider_registry.upsert(dialog.provider_config(), dialog.api_key())
            self._refresh_provider_table()

    def _selected_provider_id(self) -> str | None:
        row = self.provider_table.currentRow()
        if row < 0:
            return None
        item = self.provider_table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _remove_selected_provider(self) -> None:
        provider_id = self._selected_provider_id()
        provider = self.provider_registry.get(provider_id) if provider_id else None
        if not provider:
            return
        answer = QMessageBox.question(
            self,
            "Remove model provider",
            f"Remove {provider.name}? Its saved API key will also be deleted.",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.provider_registry.remove(provider.id)
            self._refresh_provider_table()

    def _refresh_provider_table(self) -> None:
        providers = self.provider_registry.list_providers()
        self.provider_table.setRowCount(len(providers))
        for row, provider in enumerate(providers):
            name_item = QTableWidgetItem(provider.name)
            name_item.setData(Qt.ItemDataRole.UserRole, provider.id)
            model_item = QTableWidgetItem(provider.model)
            endpoint_item = QTableWidgetItem(provider.base_url or "Provider default")
            if provider.kind is ProviderKind.OLLAMA:
                credential_status = "Not required"
            else:
                credential_status = (
                    "Stored securely"
                    if self.provider_registry.has_credentials(provider.id)
                    else "Missing"
                )
            credentials_item = QTableWidgetItem(credential_status)
            for column, item in enumerate(
                [name_item, model_item, endpoint_item, credentials_item]
            ):
                self.provider_table.setItem(row, column, item)

    def _selected_server_id(self) -> str | None:
        row = self.server_table.currentRow()
        if row < 0:
            return None
        item = self.server_table.item(row, 1)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _toggle_selected_server(self) -> None:
        server_id = self._selected_server_id()
        if not server_id:
            return
        server = self.registry.get(server_id)
        if server:
            self.registry.set_enabled(server_id, not server.enabled)
            self._refresh_server_table()

    def _remove_selected_server(self) -> None:
        server_id = self._selected_server_id()
        if not server_id:
            return
        server = self.registry.get(server_id)
        if not server:
            return
        answer = QMessageBox.question(
            self,
            "Remove MCP server",
            f"Remove {server.name} from CHERRY? Stored credentials are not deleted automatically.",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.registry.remove(server_id)
            self.probe_results.pop(server_id, None)
            self._refresh_server_table()

    def _test_selected_server(self) -> None:
        server_id = self._selected_server_id()
        server = self.registry.get(server_id) if server_id else None
        if not server:
            QMessageBox.information(self, "Test MCP", "Select an MCP server first.")
            return

        self.test_server_button.setEnabled(False)
        self.status_label.setText(f"Connecting to {server.name} and discovering tools...")
        thread = threading.Thread(
            target=self._probe_server_worker,
            args=(server,),
            daemon=True,
            name=f"mcp-probe-{server.id}",
        )
        thread.start()

    def _probe_server_worker(self, server) -> None:
        result = asyncio.run(probe_server_safely(server))
        self.probe_signals.finished.emit(result)

    def _probe_finished(self, result: McpProbeResult) -> None:
        self.test_server_button.setEnabled(True)
        self.probe_results[result.server_id] = result
        self._refresh_server_table()

        server = self.registry.get(result.server_id)
        display_name = server.name if server else result.server_id
        if result.connected:
            tool_names = ", ".join(tool.name for tool in result.tools) or "no tools"
            self.status_label.setText(
                f"Connected to {display_name} using MCP {result.protocol_version}. "
                f"Discovered: {tool_names}."
            )
            QMessageBox.information(
                self,
                "MCP connection successful",
                f"{display_name} exposed {len(result.tools)} tool(s):\n{tool_names}",
            )
            return

        self.status_label.setText(f"Could not connect to {display_name}: {result.error}")
        QMessageBox.warning(
            self,
            "MCP connection failed",
            result.error or "The server did not provide an error message.",
        )

    def _refresh_server_table(self) -> None:
        servers = self.registry.list_servers()
        self.server_table.setRowCount(len(servers))
        for row, server in enumerate(servers):
            enabled_item = QTableWidgetItem("Yes" if server.enabled else "No")
            name_item = QTableWidgetItem(server.name)
            name_item.setData(Qt.ItemDataRole.UserRole, server.id)
            transport_item = QTableWidgetItem(server.transport.value)
            applications_item = QTableWidgetItem(", ".join(server.app_matchers) or "Any")
            trust_item = QTableWidgetItem("Trusted" if server.trusted else "Unverified")
            probe_result = self.probe_results.get(server.id)
            if probe_result is None:
                status = "Not tested"
            elif probe_result.connected:
                status = f"Connected ({len(probe_result.tools)} tools)"
            else:
                status = "Failed"
            status_item = QTableWidgetItem(status)
            for column, item in enumerate(
                [
                    enabled_item,
                    name_item,
                    transport_item,
                    applications_item,
                    trust_item,
                    status_item,
                ]
            ):
                self.server_table.setItem(row, column, item)

    def closeEvent(self, event) -> None:  # noqa: N802
        self.hide()
        event.ignore()

