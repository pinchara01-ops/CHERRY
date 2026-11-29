import asyncio
import json
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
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

from cherry.core.agent import AgentRunner
from cherry.core.models import InteractionMode
from cherry.core.tools import AgentResult, ToolDefinition
from cherry.desktop.automation import DesktopToolExecutor, WindowsAutomation
from cherry.desktop.capture import image_has_visual_detail
from cherry.desktop.overlay import CursorCompanionOverlay
from cherry.desktop.windows import ActiveWindow, get_active_window
from cherry.integrations.catalog import build_tool_catalog
from cherry.integrations.client import McpProbeResult, probe_server_safely
from cherry.integrations.executor import CompositeToolExecutor
from cherry.integrations.registry import McpRegistry
from cherry.providers.client import ProviderProbeResult, create_model_session, probe_provider
from cherry.providers.models import ProviderKind
from cherry.providers.registry import ProviderRegistry
from cherry.providers.transcription import transcribe_audio
from cherry.ui.add_provider_dialog import AddProviderDialog
from cherry.ui.add_server_dialog import AddServerDialog
from cherry.ui.cursor_palette import CursorPalette
from cherry.voice import VoiceRecorder


class ProbeSignals(QObject):
    finished = Signal(object)


class ProviderProbeSignals(QObject):
    finished = Signal(object)


class AgentSignals(QObject):
    progress = Signal(str)
    finished = Signal(object)
    failed = Signal(str)
    approval_requested = Signal(object)
    guide_requested = Signal(int, int, str)
    transcription_finished = Signal(str)
    transcription_failed = Signal(str)


@dataclass(slots=True)
class ApprovalRequest:
    tool: ToolDefinition
    arguments: dict
    completed: threading.Event
    approved: bool = False


@dataclass(frozen=True, slots=True)
class AgentRunOutcome:
    result: AgentResult
    warnings: tuple[str, ...]


class CherryMainWindow(QMainWindow):
    def __init__(
        self,
        registry: McpRegistry,
        provider_registry: ProviderRegistry | None = None,
    ) -> None:
        super().__init__()
        self.registry = registry
        self.provider_registry = provider_registry or ProviderRegistry()
        self._updating_provider_selection = False
        self.overlay = CursorCompanionOverlay()
        self.cursor_palette = CursorPalette()
        self.cursor_palette.submitted.connect(self._receive_cursor_prompt)
        self.active_window: ActiveWindow | None = None
        self.probe_results: dict[str, McpProbeResult] = {}
        self.provider_probe_results: dict[str, ProviderProbeResult] = {}
        self.probe_signals = ProbeSignals(self)
        self.probe_signals.finished.connect(self._probe_finished)
        self.provider_probe_signals = ProviderProbeSignals(self)
        self.provider_probe_signals.finished.connect(self._provider_probe_finished)
        self.agent_signals = AgentSignals(self)
        self.agent_signals.finished.connect(self._agent_finished)
        self.agent_signals.failed.connect(self._agent_failed)
        self.agent_signals.approval_requested.connect(self._handle_approval_request)
        self.agent_signals.guide_requested.connect(self._show_agent_guidance)
        self.agent_signals.transcription_finished.connect(self._transcription_finished)
        self.agent_signals.transcription_failed.connect(self._transcription_failed)
        self.agent_running = False
        self.voice_recorder = VoiceRecorder(self)
        self.voice_recorder.recording_started.connect(self._voice_recording_started)
        self.voice_recorder.recording_finished.connect(self._voice_recording_finished)
        self.voice_recorder.error.connect(self._transcription_failed)

        self.setWindowTitle("CHERRY")
        self.resize(920, 620)
        self._apply_palette()

        tabs = QTabWidget()
        tabs.addTab(self._build_companion_tab(), "Companion")
        tabs.addTab(self._build_models_tab(), "Models")
        tabs.addTab(self._build_mcp_tab(), "MCP Hub")
        self.setCentralWidget(tabs)

        self.agent_signals.progress.connect(self._agent_progress)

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
        provider_label = QLabel("Model")
        self.provider_input = QComboBox()
        self.provider_input.currentIndexChanged.connect(self._provider_combo_changed)
        mode_row.addWidget(provider_label)
        mode_row.addWidget(self.provider_input, 1)
        self.screenshot_input = QCheckBox("Include window screenshot")
        self.screenshot_input.setChecked(True)
        self.screenshot_input.setToolTip(
            "The active-window image is sent to the selected model provider."
        )
        mode_row.addWidget(self.screenshot_input)
        mode_row.addStretch()

        self.prompt_input = QTextEdit()
        self.prompt_input.setPlaceholderText(
            "Ask about the active application, request visual guidance, or propose an action..."
        )
        self.prompt_input.setMaximumHeight(150)

        action_row = QHBoxLayout()
        self.run_button = QPushButton("Run with CHERRY")
        self.run_button.clicked.connect(self._run_prompt)
        self.voice_button = QPushButton("Start voice")
        self.voice_button.setToolTip(
            "Click to start, then click again to stop and transcribe with OpenAI."
        )
        self.voice_button.clicked.connect(self._toggle_voice_recording)
        test_cursor_button = QPushButton("Test cursor companion")
        test_cursor_button.clicked.connect(self._show_cursor_demo)
        inspect_button = QPushButton("Inspect available MCPs")
        inspect_button.clicked.connect(self._show_matching_servers)
        action_row.addWidget(self.run_button)
        action_row.addWidget(self.voice_button)
        action_row.addWidget(test_cursor_button)
        action_row.addWidget(inspect_button)
        action_row.addStretch()

        self.status_label = QLabel("Ready. Choose a model, mode, and request.")
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("padding: 12px; color: #ffd0da;")

        self.response_view = QTextEdit()
        self.response_view.setReadOnly(True)
        self.response_view.setPlaceholderText("CHERRY's response and executed steps appear here.")

        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addSpacing(14)
        layout.addWidget(self.active_app_label)
        layout.addLayout(mode_row)
        layout.addWidget(self.prompt_input)
        layout.addLayout(action_row)
        layout.addWidget(self.status_label)
        layout.addWidget(self.response_view, 1)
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

        self.provider_table = QTableWidget(0, 5)
        self.provider_table.setHorizontalHeaderLabels(
            ["Provider", "Model", "Endpoint", "Credentials", "Status"]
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
        self.provider_table.itemSelectionChanged.connect(
            self._provider_table_selection_changed
        )

        buttons = QHBoxLayout()
        add_button = QPushButton("Connect model")
        add_button.clicked.connect(self._add_provider)
        self.test_provider_button = QPushButton("Test connection")
        self.test_provider_button.clicked.connect(self._test_selected_provider)
        remove_button = QPushButton("Remove")
        remove_button.clicked.connect(self._remove_selected_provider)
        buttons.addWidget(add_button)
        buttons.addWidget(self.test_provider_button)
        buttons.addWidget(remove_button)
        buttons.addStretch()

        layout.addWidget(heading)
        layout.addWidget(description)
        layout.addWidget(self.provider_table)
        layout.addLayout(buttons)
        return page

    def _refresh_active_window(self) -> None:
        active_window = get_active_window()
        if active_window and active_window.process_id != os.getpid():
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
        WindowsAutomation().move_cursor(center.x(), center.y())
        self.overlay.point_to(
            QPoint(center.x(), center.y()), "CHERRY moved your real pointer here"
        )

    def summon_cursor_palette(self) -> None:
        self._refresh_active_window()
        self.cursor_palette.summon()

    def _receive_cursor_prompt(self, prompt: str, mode: InteractionMode) -> None:
        mode = InteractionMode(mode)
        self.prompt_input.setPlainText(prompt)
        self.mode_input.setCurrentIndex(self.mode_input.findData(mode))
        self.show()
        self.raise_()
        self.activateWindow()
        self._run_prompt()

    def _run_prompt(self) -> None:
        if self.agent_running:
            return
        prompt = self.prompt_input.toPlainText().strip()
        if not prompt:
            QMessageBox.information(self, "Run CHERRY", "Enter a request first.")
            return
        provider_id = self.provider_input.currentData()
        provider = self.provider_registry.get(provider_id) if provider_id else None
        if not provider:
            QMessageBox.warning(
                self,
                "No model connected",
                "Connect OpenAI, Anthropic, or local Ollama in the Models tab first.",
            )
            return
        if not self.provider_registry.has_credentials(provider.id):
            QMessageBox.warning(
                self,
                "Missing credentials",
                f"{provider.name} does not have a saved API key.",
            )
            return

        active = self.active_window or get_active_window()
        active_application = active.executable_name if active else "Unknown"
        active_title = active.title if active else ""
        active_bounds = (
            (active.left, active.top, active.right, active.bottom) if active else None
        )
        mode = self._selected_mode()
        screen_image = (
            self._capture_window(
                active,
                restore_cherry=mode is InteractionMode.EXPLAIN,
            )
            if active and self.screenshot_input.isChecked()
            else None
        )
        servers = self.registry.matching_servers(active_application)
        api_key = self.provider_registry.get_api_key(provider.id)

        self.agent_running = True
        self.run_button.setEnabled(False)
        self.response_view.clear()
        self.status_label.setText("Building the tool catalog...")
        thread = threading.Thread(
            target=self._agent_worker,
            args=(
                provider,
                api_key,
                prompt,
                mode,
                active_application,
                active_title,
                active_bounds,
                screen_image,
                active.handle if active else None,
                servers,
            ),
            daemon=True,
            name="cherry-agent-run",
        )
        thread.start()
        if mode is not InteractionMode.EXPLAIN and active:
            self.hide()

    def _selected_mode(self) -> InteractionMode:
        return InteractionMode(self.mode_input.currentData())

    def _toggle_voice_recording(self) -> None:
        if self.agent_running:
            return
        if self.voice_recorder.is_recording:
            self.voice_recorder.stop()
        else:
            self.voice_recorder.start()

    def _voice_recording_started(self) -> None:
        self.voice_button.setText("Stop & transcribe")
        self.status_label.setText("Listening... click again when you are done.")

    def _voice_recording_finished(self, audio_path: str) -> None:
        provider_id = self.provider_input.currentData()
        provider = self.provider_registry.get(provider_id) if provider_id else None
        if not provider:
            Path(audio_path).unlink(missing_ok=True)
            self._transcription_failed("Connect and select an OpenAI model first.")
            return
        self.voice_button.setEnabled(False)
        self.status_label.setText("Transcribing your request...")
        api_key = self.provider_registry.get_api_key(provider.id)
        thread = threading.Thread(
            target=self._transcription_worker,
            args=(provider, api_key, Path(audio_path)),
            daemon=True,
            name="cherry-transcription",
        )
        thread.start()

    def _transcription_worker(self, provider, api_key, audio_path: Path) -> None:
        try:
            text = asyncio.run(transcribe_audio(provider, api_key, audio_path))
        except Exception as error:
            self.agent_signals.transcription_failed.emit(
                str(error) or type(error).__name__
            )
        else:
            self.agent_signals.transcription_finished.emit(text)
        finally:
            audio_path.unlink(missing_ok=True)

    def _transcription_finished(self, text: str) -> None:
        self.voice_button.setEnabled(True)
        self.voice_button.setText("Start voice")
        self.prompt_input.setPlainText(text)
        self.status_label.setText("Voice request transcribed. Starting CHERRY...")
        self._run_prompt()

    def _transcription_failed(self, error: str) -> None:
        self.voice_button.setEnabled(True)
        self.voice_button.setText("Start voice")
        self.status_label.setText(f"Voice input failed: {error}")

    def _agent_worker(
        self,
        provider,
        api_key,
        prompt,
        mode,
        active_application,
        active_title,
        active_bounds,
        screen_image,
        target_window_handle,
        servers,
    ) -> None:
        async def run_agent() -> AgentRunOutcome:
            catalog = await build_tool_catalog(servers)
            automation = WindowsAutomation(
                lambda x, y, label: self.agent_signals.guide_requested.emit(
                    x, y, label
                ),
                target_window_handle=target_window_handle,
            )
            executor = CompositeToolExecutor(
                DesktopToolExecutor(automation),
                servers,
            )
            runner = AgentRunner(
                create_model_session(provider, api_key),
                executor,
                mode,
                approval_callback=self._request_approval,
                progress_callback=self.agent_signals.progress.emit,
            )
            result = await runner.run(
                prompt,
                catalog.tools,
                active_application,
                active_title,
                active_bounds,
                screen_image,
            )
            return AgentRunOutcome(result, catalog.warnings)

        try:
            outcome = asyncio.run(run_agent())
        except Exception as error:
            self.agent_signals.failed.emit(str(error) or type(error).__name__)
            return
        self.agent_signals.finished.emit(outcome)

    def _capture_window(
        self,
        active: ActiveWindow,
        *,
        restore_cherry: bool = False,
    ) -> str | None:
        center = QPoint(
            (active.left + active.right) // 2,
            (active.top + active.bottom) // 2,
        )
        screen = QGuiApplication.screenAt(center) or QGuiApplication.primaryScreen()
        if not screen:
            return None
        pixmap = screen.grabWindow(active.handle)
        if pixmap.isNull() or not image_has_visual_detail(pixmap.toImage()):
            was_visible = self.isVisible()
            self.overlay.hide()
            self.hide()
            QApplication.processEvents()
            try:
                WindowsAutomation(target_window_handle=active.handle).focus_target()
                time.sleep(0.2)
                QApplication.processEvents()
                geometry = screen.geometry()
                pixmap = screen.grabWindow(
                    0,
                    active.left - geometry.left(),
                    active.top - geometry.top(),
                    max(1, active.right - active.left),
                    max(1, active.bottom - active.top),
                )
            finally:
                if restore_cherry and was_visible:
                    self.show()
                    self.raise_()
                    self.activateWindow()
                    QApplication.processEvents()
        if pixmap.isNull() or not image_has_visual_detail(pixmap.toImage()):
            return None
        encoded = QByteArray()
        buffer = QBuffer(encoded)
        if not buffer.open(QIODevice.OpenModeFlag.WriteOnly):
            return None
        if not pixmap.save(buffer, "PNG"):
            return None
        return "data:image/png;base64," + bytes(encoded.toBase64()).decode("ascii")

    def _request_approval(self, tool: ToolDefinition, arguments: dict) -> bool:
        request = ApprovalRequest(tool, arguments, threading.Event())
        self.agent_signals.approval_requested.emit(request)
        if not request.completed.wait(timeout=120):
            return False
        return request.approved

    def _handle_approval_request(self, request: ApprovalRequest) -> None:
        arguments = json.dumps(request.arguments, indent=2, ensure_ascii=False)
        answer = QMessageBox.question(
            self,
            "Approve CHERRY action",
            f"Tool: {request.tool.name}\nRisk: {request.tool.risk.value}\n\n{arguments}",
        )
        request.approved = answer == QMessageBox.StandardButton.Yes
        request.completed.set()

    def _show_agent_guidance(self, x: int, y: int, label: str) -> None:
        self.overlay.point_to(QPoint(x, y), label)

    def _agent_progress(self, message: str) -> None:
        self.status_label.setText(message)

    def _agent_finished(self, outcome: AgentRunOutcome) -> None:
        self.agent_running = False
        self.run_button.setEnabled(True)
        result = outcome.result
        lines = [result.text]
        if result.executions:
            lines.extend(["", "Executed steps:"])
            for record in result.executions:
                marker = "blocked" if record.blocked else "done"
                lines.append(f"• [{marker}] {record.name}: {record.output}")
        if outcome.warnings:
            lines.extend(["", "Connector warnings:"])
            lines.extend(f"• {warning}" for warning in outcome.warnings)
        self.response_view.setPlainText("\n".join(lines))
        auto_summary = (
            f" Auto selected {result.effective_mode.value.title()}."
            if self._selected_mode() is InteractionMode.AUTO
            else ""
        )
        self.status_label.setText(
            f"Completed in {result.turns} model turn(s) with "
            f"{len(result.executions)} tool request(s).{auto_summary}"
        )
        self.show()
        self.raise_()
        self.activateWindow()

    def _agent_failed(self, error: str) -> None:
        self.agent_running = False
        self.run_button.setEnabled(True)
        self.status_label.setText(f"CHERRY stopped: {error}")
        self.response_view.setPlainText(
            "The request could not be completed.\n\n"
            f"{error}\n\nCheck the model endpoint, API key, and MCP connection."
        )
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
            self.registry.upsert(dialog.server_config(), dialog.bearer_token())
            self._refresh_server_table()

    def _add_provider(self) -> None:
        dialog = AddProviderDialog(self)
        if dialog.exec():
            provider = dialog.provider_config()
            self.provider_registry.upsert(provider, dialog.api_key())
            self.provider_registry.set_active_provider(provider.id)
            self._refresh_provider_table()

    def _provider_combo_changed(self, _index: int) -> None:
        if self._updating_provider_selection:
            return
        provider_id = self.provider_input.currentData()
        if provider_id:
            self._activate_provider(provider_id)

    def _provider_table_selection_changed(self) -> None:
        if self._updating_provider_selection:
            return
        provider_id = self._selected_provider_id()
        if provider_id:
            self._activate_provider(provider_id)

    def _activate_provider(self, provider_id: str) -> None:
        provider = self.provider_registry.get(provider_id)
        if not provider:
            return
        self._updating_provider_selection = True
        try:
            combo_index = self.provider_input.findData(provider_id)
            if combo_index >= 0:
                self.provider_input.setCurrentIndex(combo_index)
            for row in range(self.provider_table.rowCount()):
                item = self.provider_table.item(row, 0)
                if item and item.data(Qt.ItemDataRole.UserRole) == provider_id:
                    self.provider_table.selectRow(row)
                    break
        finally:
            self._updating_provider_selection = False
        self.provider_registry.set_active_provider(provider_id)
        self.status_label.setText(
            f"Active model: {provider.name} · {provider.model}"
        )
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
            self.provider_probe_results.pop(provider.id, None)
            self._refresh_provider_table()

    def _test_selected_provider(self) -> None:
        provider_id = self._selected_provider_id()
        provider = self.provider_registry.get(provider_id) if provider_id else None
        if not provider:
            QMessageBox.information(self, "Test model", "Select a model provider first.")
            return
        self.test_provider_button.setEnabled(False)
        api_key = self.provider_registry.get_api_key(provider.id)
        thread = threading.Thread(
            target=self._provider_probe_worker,
            args=(provider, api_key),
            daemon=True,
            name=f"provider-probe-{provider.id}",
        )
        thread.start()

    def _provider_probe_worker(self, provider, api_key) -> None:
        result = asyncio.run(probe_provider(provider, api_key))
        self.provider_probe_signals.finished.emit(result)

    def _provider_probe_finished(self, result: ProviderProbeResult) -> None:
        self.test_provider_button.setEnabled(True)
        self.provider_probe_results[result.provider_id] = result
        self._refresh_provider_table()
        if result.connected:
            QMessageBox.information(self, "Model connection", result.detail)
        else:
            QMessageBox.warning(self, "Model connection failed", result.detail)

    def _refresh_provider_table(self) -> None:
        providers = self.provider_registry.list_providers()
        selected_id = self.provider_registry.active_provider_id
        self._updating_provider_selection = True
        try:
            self.provider_input.clear()
            for provider in providers:
                self.provider_input.addItem(
                    f"{provider.name} · {provider.model}", provider.id
                )
            if selected_id:
                selected_index = self.provider_input.findData(selected_id)
                if selected_index >= 0:
                    self.provider_input.setCurrentIndex(selected_index)
            self.provider_table.setRowCount(len(providers))
            selected_row = -1
            for row, provider in enumerate(providers):
                active_prefix = "✓ " if provider.id == selected_id else ""
                name_item = QTableWidgetItem(f"{active_prefix}{provider.name}")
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
                probe = self.provider_probe_results.get(provider.id)
                status_item = QTableWidgetItem(
                    "Ready"
                    if probe and probe.connected
                    else "Failed"
                    if probe
                    else "Not tested"
                )
                for column, item in enumerate(
                    [
                        name_item,
                        model_item,
                        endpoint_item,
                        credentials_item,
                        status_item,
                    ]
                ):
                    self.provider_table.setItem(row, column, item)
                if provider.id == selected_id:
                    selected_row = row
            if selected_row >= 0:
                self.provider_table.selectRow(selected_row)
        finally:
            self._updating_provider_selection = False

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
        server = self.registry.get_resolved(server_id) if server_id else None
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

