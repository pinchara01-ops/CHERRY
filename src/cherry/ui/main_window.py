import asyncio
import json
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QCursor, QDesktopServices, QGuiApplication, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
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

from cherry.core.models import ScreenPermission
from cherry.desktop.annotations import AnnotationOverlay
from cherry.desktop.capture import exclude_from_capture, set_visible_in_recordings
from cherry.desktop.overlay import CursorCompanionOverlay, to_logical
from cherry.desktop.push_to_talk import LABELS, HoldToTalk, TalkEvent
from cherry.desktop.stuck import StuckDetector, idle_seconds, is_full_screen
from cherry.desktop.windows import ActiveWindow, get_active_window
from cherry.desktop.windows_environment import WindowsDesktop, process_at
from cherry.files.access import SharedFolders
from cherry.integrations.client import McpProbeResult, probe_server_safely
from cherry.integrations.registry import McpRegistry
from cherry.providers.client import ProviderProbeResult, probe_provider
from cherry.providers.elevenlabs import ElevenLabs
from cherry.providers.models import ProviderKind
from cherry.providers.registry import ProviderRegistry
from cherry.providers.transcription import transcribe_audio
from cherry.providers.voice_settings import VoiceSettings
from cherry.runtime.attachments import Attachment, attach_file, attach_text
from cherry.runtime.companion import CompanionRuntime
from cherry.runtime.links import find_links, is_safe, means_yes, without_links
from cherry.runtime.memory import ConversationMemory
from cherry.runtime.pipeline import ConsentRequest, TurnResult, TurnStatus
from cherry.runtime.point_watch import PointState, PointWatcher
from cherry.runtime.preferences import Look, Personality, Preferences
from cherry.ui.add_provider_dialog import AddProviderDialog
from cherry.ui.add_server_dialog import AddServerDialog
from cherry.ui.character_tab import CharacterTab
from cherry.ui.companion import Companion
from cherry.ui.cursor_palette import CursorPalette
from cherry.ui.files_tab import FilesTab
from cherry.ui.instruction_panel import InstructionPanel
from cherry.ui.memory_dialog import MemoryDialog
from cherry.ui.offer_bubble import OfferBubble
from cherry.ui.pill import CherryPill, PillState
from cherry.ui.speaker import Speaker
from cherry.ui.stop_button import StopButton
from cherry.ui.voice_tab import VoiceTab
from cherry.ui.whiteboard import Whiteboard
from cherry.voice import VoiceRecorder

CONSENT_TIMEOUT_SECONDS = 120
DRAWING_SECONDS = 25
SPOKEN_STOPS = {"stop", "cancel", "stop it", "be quiet", "quiet"}
OFFERS = {
    Personality.PLAYFUL: "Hmm, that one putting up a fight? Say the word and I'll help.",
    Personality.PLAIN: "You seem to be stuck. Would you like some help?",
}


class ProbeSignals(QObject):
    finished = Signal(object)


class ProviderProbeSignals(QObject):
    finished = Signal(object)


class AgentSignals(QObject):
    progress = Signal(str)
    finished = Signal(object)
    failed = Signal(str)
    consent_requested = Signal(object)
    transcription_finished = Signal(str)
    transcription_failed = Signal(str)


@dataclass(slots=True)
class PendingConsent:
    request: ConsentRequest
    completed: threading.Event
    approved: bool = False


class CherryMainWindow(QMainWindow):
    def __init__(
        self,
        registry: McpRegistry,
        provider_registry: ProviderRegistry | None = None,
        memory: ConversationMemory | None = None,
        voice: VoiceSettings | None = None,
        folders: SharedFolders | None = None,
        pill_store: Path | None = None,
        preferences: Preferences | None = None,
    ) -> None:
        super().__init__()
        self.registry = registry
        self.provider_registry = provider_registry or ProviderRegistry()
        self._updating_provider_selection = False
        self.overlay = CursorCompanionOverlay()
        self.annotations = AnnotationOverlay()
        self.whiteboard = Whiteboard()
        self.whiteboard.next_requested.connect(self._next_lesson_step)
        self.drawing: TurnResult | None = None
        self._drawing_window: ActiveWindow | None = None
        self._drawing_deadline = 0.0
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
        self.agent_signals.consent_requested.connect(self._handle_consent_request)
        self.agent_signals.transcription_finished.connect(self._transcription_finished)
        self.agent_signals.transcription_failed.connect(self._transcription_failed)
        self.agent_running = False
        self._requested_from_window = False
        self._stop_requested = threading.Event()
        self.stop_button = StopButton()
        self.stop_button.clicked.connect(self.stop_cherry)
        self.point_watcher: PointWatcher | None = None
        self._include_screenshot = True
        self.desktop = WindowsDesktop(include_screenshot=lambda: self._include_screenshot)
        self.memory = memory or ConversationMemory()
        self.folders = folders or SharedFolders()
        self.preferences = preferences or Preferences()
        self.runtime = CompanionRuntime(
            self.provider_registry,
            self.registry,
            self.desktop,
            consent=self._request_consent,
            progress=self.agent_signals.progress.emit,
            memory=self.memory,
            folders=self.folders,
            preferences=self.preferences,
        )
        self.voice_recorder = VoiceRecorder(self)
        self.voice_recorder.recording_started.connect(self._voice_recording_started)
        self.voice_recorder.recording_finished.connect(self._voice_recording_finished)
        self.voice_recorder.error.connect(self._transcription_failed)
        self.voice_settings = voice or VoiceSettings()
        self.speaker = Speaker(self.voice_settings, self)
        self.speaker.speaking_changed.connect(self._speaking_changed)
        self.speaker.failed.connect(self._voice_problem)
        self.hold_to_talk = HoldToTalk(self.voice_settings.shortcut)
        self.instructions = InstructionPanel()
        # Whether this conversation is being spoken, so follow-ups are spoken too.
        self._spoken = False
        self._tag_dismissed = False
        # Dropped items waiting to go with the next request.
        self.attached: list[Attachment] = []
        self._pill_store = pill_store
        self.pill = self._make_presence()
        self.instructions.open_requested.connect(self.open_link)
        self.offer = OfferBubble()
        self.offer.accepted.connect(self._accept_offer)
        self.offer.declined.connect(self._decline_offer)
        self.stuck = StuckDetector()

        self.setWindowTitle("CHERRY")
        self.resize(920, 620)
        self._apply_palette()

        tabs = QTabWidget()
        tabs.addTab(self._build_companion_tab(), "Companion")
        tabs.addTab(self._build_models_tab(), "Models")
        self.voice_tab = VoiceTab(self.voice_settings)
        self.voice_tab.changed.connect(self._voice_preferences_changed)
        self.voice_tab.test_requested.connect(self.speaker.say)
        tabs.addTab(self.voice_tab, "Voice")
        self.files_tab = FilesTab(self.folders)
        tabs.addTab(self.files_tab, "Files")
        self.character_tab = CharacterTab(self.preferences)
        self.character_tab.changed.connect(self._preferences_changed)
        tabs.addTab(self.character_tab, "Character")
        self.tabs = tabs
        tabs.addTab(self._build_mcp_tab(), "MCP Hub")
        self.setCentralWidget(tabs)

        self.agent_signals.progress.connect(self._agent_progress)

        self.active_window_timer = QTimer(self)
        self.active_window_timer.timeout.connect(self._refresh_active_window)
        self.active_window_timer.start(750)
        self.point_timer = QTimer(self)
        self.point_timer.timeout.connect(self._poll_pointed_control)
        self.point_timer.start(50)
        self.talk_timer = QTimer(self)
        self.talk_timer.timeout.connect(self._poll_hold_to_talk)
        self.talk_timer.start(30)
        self.stuck_timer = QTimer(self)
        self.stuck_timer.timeout.connect(self._poll_stuck)
        self.stuck_timer.start(2000)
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
        permission_label = QLabel("CHERRY may act on screen")
        self.permission_input = QComboBox()
        self.permission_input.addItem("Ask first", ScreenPermission.ASK)
        self.permission_input.addItem("Never", ScreenPermission.NEVER)
        mode_row.addWidget(permission_label)
        mode_row.addWidget(self.permission_input)
        provider_label = QLabel("Model")
        self.provider_input = QComboBox()
        self.provider_input.currentIndexChanged.connect(self._provider_combo_changed)
        mode_row.addWidget(provider_label)
        mode_row.addWidget(self.provider_input, 1)
        self.screenshot_input = QCheckBox("Include window screenshot")
        self.screenshot_input.setChecked(True)
        self.screenshot_input.toggled.connect(self._screenshot_toggled)
        self.screenshot_input.setToolTip(
            "The active-window image is sent to the selected model provider."
        )
        mode_row.addWidget(self.screenshot_input)
        self.recording_input = QCheckBox("Show CHERRY in recordings")
        self.recording_input.setToolTip(
            "Let screen recorders and screenshots see CHERRY. The model never does."
        )
        self.recording_input.toggled.connect(set_visible_in_recordings)
        mode_row.addWidget(self.recording_input)
        mode_row.addStretch()

        self.prompt_input = QTextEdit()
        self.prompt_input.setPlaceholderText(
            "Ask a question, say next, or tell CHERRY what to do..."
        )
        self.prompt_input.setMaximumHeight(150)

        action_row = QHBoxLayout()
        self.run_button = QPushButton("Run with CHERRY")
        self.run_button.clicked.connect(self._run_prompt)
        self.voice_button = QPushButton("Start voice")
        self.voice_button.setToolTip(
            "Click to start, then click again to stop. Or hold the shortcut set in the Voice tab."
        )
        self.voice_button.clicked.connect(self._toggle_voice_recording)
        test_cursor_button = QPushButton("Test cursor companion")
        test_cursor_button.clicked.connect(self._show_cursor_demo)
        new_task_button = QPushButton("New task")
        new_task_button.setToolTip(
            "End the current task and conversation. Notes and past tasks are kept."
        )
        new_task_button.clicked.connect(self._start_new_task)
        memory_button = QPushButton("Memory")
        memory_button.setToolTip("See or delete what CHERRY remembers.")
        memory_button.clicked.connect(self._show_memory)
        inspect_button = QPushButton("Inspect available MCPs")
        inspect_button.clicked.connect(self._show_matching_servers)
        action_row.addWidget(self.run_button)
        action_row.addWidget(self.voice_button)
        action_row.addWidget(new_task_button)
        action_row.addWidget(memory_button)
        action_row.addWidget(test_cursor_button)
        action_row.addWidget(inspect_button)
        action_row.addStretch()

        self.status_label = QLabel("Ready. Choose a model and ask.")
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
            self.desktop.last_external = active_window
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
        # The real pointer takes physical pixels; Qt positions are scaled.
        origin = screen.geometry().topLeft()
        ratio = screen.devicePixelRatio()
        self.desktop.automation.move_cursor(
            origin.x() + round((center.x() - origin.x()) * ratio),
            origin.y() + round((center.y() - origin.y()) * ratio),
        )
        self.overlay.point_to(center, "CHERRY moved your real pointer here")

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        exclude_from_capture(int(self.winId()))

    def summon_cursor_palette(self) -> None:
        self._refresh_active_window()
        self.cursor_palette.summon()

    def _receive_cursor_prompt(self, prompt: str) -> None:
        self.prompt_input.setPlainText(prompt)
        self.start_turn(prompt, from_window=False)

    def _run_prompt(self) -> None:
        prompt = self.prompt_input.toPlainText().strip()
        if not prompt:
            QMessageBox.information(self, "Run CHERRY", "Enter a request first.")
            return
        self.start_turn(prompt, from_window=True)

    def start_turn(self, prompt: str, *, from_window: bool, spoken: bool = False) -> None:
        """Every trigger (typed, palette, voice, click) is the same kind of turn."""

        if self.agent_running:
            return
        if self.instructions.isVisible() and self.instructions.link and means_yes(prompt):
            self.open_link(self.instructions.link)
            return
        self.offer.hide()
        problem = self.runtime.configuration_problem()
        if problem:
            self.show()
            QMessageBox.warning(self, "Model connection", problem)
            return
        self._clear_pointer()
        self.speaker.stop()
        self._spoken = spoken
        permission = ScreenPermission(self.permission_input.currentData())
        self.agent_running = True
        self._requested_from_window = from_window
        # A new event per turn, so an earlier Stop can never cancel this one.
        self._stop_requested = threading.Event()
        self.stop_button.summon()
        self.pill.set_state(PillState.THINKING)
        attached, self.attached = tuple(self.attached), []
        self.run_button.setEnabled(False)
        self.response_view.clear()
        self.status_label.setText("Looking at the screen...")
        self._return_to_target(from_window)
        self.hide()
        thread = threading.Thread(
            target=self._agent_worker,
            args=(prompt, permission, self._stop_requested, attached),
            daemon=True,
            name="cherry-turn",
        )
        # Give Windows a moment to hand focus back before the first observation.
        # The lambda keeps the thread alive; Qt holds bound methods only weakly.
        QTimer.singleShot(200, lambda: thread.start())

    def _return_to_target(self, from_window: bool) -> None:
        """Hand focus back to the app being asked about while CHERRY still may.

        Hiding alone lets Windows pick whichever window it likes.
        """

        target = self.desktop.last_external
        active = get_active_window()
        cherry_in_front = from_window or (active and active.process_id == os.getpid())
        if not target or not cherry_in_front:
            return
        try:
            self.desktop.automation.activate_window(target.handle)
        except RuntimeError as error:
            self.status_label.setText(str(error))

    def _show_memory(self) -> None:
        if self.agent_running:
            return
        dialog = MemoryDialog(self.memory, self)
        exclude_from_capture(int(dialog.winId()))
        dialog.exec()

    def stop_cherry(self) -> None:
        """Stop the running turn, or dismiss the hint CHERRY is showing."""

        self.speaker.stop()
        if self.agent_running:
            self._stop_requested.set()
            self.status_label.setText("Stopping...")
            return
        self._clear_pointer()
        self.whiteboard.hide()
        self.status_label.setText("Stopped.")

    def _screenshot_toggled(self, checked: bool) -> None:
        self._include_screenshot = checked

    def _start_new_task(self) -> None:
        if self.agent_running:
            return
        self.runtime.new_task()
        self.attached.clear()
        self._clear_pointer()
        self.whiteboard.hide()
        self.response_view.clear()
        self.status_label.setText("Started a new task.")

    def _make_presence(self) -> CherryPill:
        """The corner character or the slim pill, wired the same way."""

        if self.preferences.look is Look.CHARACTER:
            presence = Companion(self._pill_store, self.preferences.character_folder)
            presence.menu_builder = self._build_companion_menu
        else:
            presence = CherryPill(self._pill_store)
        presence.talk_requested.connect(self._toggle_voice_recording)
        presence.type_requested.connect(self.summon_cursor_palette)
        presence.stop_requested.connect(self.stop_cherry)
        presence.open_requested.connect(self._restore_window)
        presence.files_dropped.connect(self.receive_files)
        presence.text_dropped.connect(self.receive_text)
        return presence

    def _preferences_changed(self) -> None:
        wanted = Companion if self.preferences.look is Look.CHARACTER else CherryPill
        if type(self.pill) is not wanted:
            visible = self.pill.isVisible()
            self.pill.hide()
            self.pill.deleteLater()
            self.pill = self._make_presence()
            if visible:
                self.pill.summon()
        elif isinstance(self.pill, Companion):
            self.pill.set_character(self.preferences.character_folder)

    def _build_companion_menu(self, menu) -> None:
        """Everything CHERRY offers, and what it is currently allowed to do."""

        menu.addAction("Ask (type)", self.summon_cursor_palette)
        menu.addAction("Talk", self._toggle_voice_recording)
        menu.addAction("Stop", self.stop_cherry)
        menu.addAction("New task", self._start_new_task)
        menu.addSeparator()
        acting = menu.addAction("May act on screen (asks first)")
        acting.setCheckable(True)
        acting.setChecked(
            ScreenPermission(self.permission_input.currentData()) is ScreenPermission.ASK
        )
        acting.toggled.connect(self._allow_acting)
        for label, box in (
            ("May send a screenshot", self.screenshot_input),
            ("Visible in recordings", self.recording_input),
        ):
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(box.isChecked())
            action.toggled.connect(box.setChecked)
        offers = menu.addAction("May offer help when stuck")
        offers.setCheckable(True)
        offers.setChecked(self.preferences.offer_help)
        offers.toggled.connect(self.character_tab.offer_input.setChecked)
        menu.addSeparator()
        menu.addAction("Memory", self._show_memory)
        for name in ("Files", "Voice", "Character", "MCP Hub", "Models"):
            menu.addAction(name, lambda name=name: self._open_tab(name))
        menu.addAction("Open CHERRY", self._restore_window)
        menu.addSeparator()
        menu.addAction("Hide until CHERRY restarts", self.pill.hide)

    def _allow_acting(self, allowed: bool) -> None:
        wanted = ScreenPermission.ASK if allowed else ScreenPermission.NEVER
        self.permission_input.setCurrentIndex(self.permission_input.findData(wanted))

    def _open_tab(self, name: str) -> None:
        for index in range(self.tabs.count()):
            if self.tabs.tabText(index) == name:
                self.tabs.setCurrentIndex(index)
        self._restore_window()

    def _show_state(self, state: PillState, seconds: int) -> None:
        self.pill.set_state(state)
        shown = self.pill

        def settle() -> None:
            if shown is self.pill and shown.state is state:
                shown.set_state(PillState.IDLE)

        QTimer.singleShot(seconds * 1000, settle)

    def open_link(self, url: str) -> None:
        """Only ever called from the user's own click or yes."""

        if not is_safe(url):
            self._notice("That link looks unusual, so I have not opened it.")
            return
        QDesktopServices.openUrl(QUrl(url))
        self.instructions.dismiss_link()
        self.status_label.setText("Opened the link in your browser.")

    def _poll_stuck(self) -> None:
        if (
            not self.preferences.offer_help
            or self.agent_running
            or not self.pill.isVisible()
            or self.instructions.isVisible()
            or self.whiteboard.isVisible()
            or self.speaker.speaking
        ):
            return
        active = get_active_window()
        if not active or active.process_id == os.getpid():
            return
        if self.stuck.update(
            active.handle,
            active.executable_name,
            idle_seconds(),
            is_full_screen(active.left, active.top, active.right, active.bottom),
            time.monotonic(),
        ):
            self.offer.offer(OFFERS[self.preferences.personality], self.pill.geometry())
            self.pill.set_state(PillState.OFFERING)
            QTimer.singleShot(20_000, self._withdraw_offer)

    def _withdraw_offer(self) -> None:
        if self.offer.isVisible():
            self.offer.hide()
            self.pill.set_state(PillState.IDLE)

    def _accept_offer(self) -> None:
        self.pill.set_state(PillState.IDLE)
        self.start_turn(
            "I seem to be stuck on this screen. What should I try next?", from_window=False
        )

    def _decline_offer(self) -> None:
        self.pill.set_state(PillState.IDLE)
        self.stuck.declined(time.monotonic())

    def receive_files(self, paths: list[str]) -> None:
        """Files are attached to the next question; a folder is offered for sharing."""

        problems: list[str] = []
        for path in map(Path, paths):
            if path.is_dir():
                self._offer_folder(path)
                continue
            try:
                self._attach(attach_file(path))
            except (OSError, ValueError) as error:
                problems.append(str(error))
        if problems:
            self._notice(" ".join(problems), seconds=8)

    def receive_text(self, text: str) -> None:
        attachment = attach_text(text)
        if attachment:
            self._attach(attachment)

    def _attach(self, attachment: Attachment) -> None:
        self.attached = [*self.attached, attachment][-5:]
        names = ", ".join(item.name for item in self.attached)
        self._notice(f"Attached: {names}. Now type or say your question.", seconds=7)

    def _offer_folder(self, folder: Path) -> None:
        answer = QMessageBox.question(
            None,
            "Share a folder",
            f"Let CHERRY search and read files in this folder and its subfolders?\n\n{folder}\n\n"
            "What it reads is sent to your model provider.",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.files_tab.add(folder)
            self._notice(f"CHERRY can now search {folder.name}.")

    def _toggle_voice_recording(self) -> None:
        if self.voice_recorder.is_recording:
            self.voice_recorder.stop()
            return
        self.speaker.stop()
        if not self._transcriber():
            self._notice("Add your ElevenLabs key in CHERRY's Voice tab to talk.")
        elif not self.agent_running:
            self.voice_recorder.start()

    def _poll_hold_to_talk(self) -> None:
        if self.speaker.speaking and self.desktop.automation.escape_pressed():
            self.speaker.stop()
        event = self.hold_to_talk.poll()
        if event is TalkEvent.START:
            self.speaker.stop()  # talking over CHERRY silences it at once
            if not self._transcriber():
                self._notice("Add your ElevenLabs key in CHERRY's Voice tab to talk.")
                return
            if not self.voice_recorder.is_recording:
                self.voice_recorder.start()
        elif event is TalkEvent.SEND:
            if self.voice_recorder.is_recording:
                self.voice_recorder.stop()
        elif event is TalkEvent.CANCEL and self.voice_recorder.is_recording:
            self.voice_recorder.cancel()
            self.pill.set_state(PillState.IDLE)
            self.voice_button.setText("Start voice")
            self.overlay.hide()

    def _transcriber(self):
        """A function that turns a recording into text, or None if voice is not set up."""

        key = self.voice_settings.api_key
        if key:
            return ElevenLabs(key).transcribe
        provider_id = self.provider_input.currentData()
        provider = self.provider_registry.get(provider_id) if provider_id else None
        if provider and provider.kind is ProviderKind.OPENAI:
            api_key = self.provider_registry.get_api_key(provider.id)
            return lambda path: transcribe_audio(provider, api_key, path)
        return None

    def _notice(self, message: str, seconds: int = 5) -> None:
        """A short message above the bottom of the screen, never over the work."""

        self.status_label.setText(message)
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if not screen:
            return
        area = screen.availableGeometry()
        self.overlay.caption(QPoint(area.center().x(), area.bottom() - 76), message)
        QTimer.singleShot(seconds * 1000, lambda: self._dismiss_notice(message))

    def _dismiss_notice(self, message: str) -> None:
        if self.overlay.label == message:
            self.overlay.hide()

    def _voice_recording_started(self) -> None:
        self.voice_button.setText("Stop & transcribe")
        self.pill.set_state(PillState.LISTENING)
        self._notice("Listening... release the keys to send.", seconds=60)

    def _voice_recording_finished(self, audio_path: str) -> None:
        transcribe = self._transcriber()
        if not transcribe:
            Path(audio_path).unlink(missing_ok=True)
            self._transcription_failed("Add your ElevenLabs key in the Voice tab first.")
            return
        self.voice_button.setEnabled(False)
        self.pill.set_state(PillState.THINKING)
        self._notice("Writing down what you said...", seconds=60)
        thread = threading.Thread(
            target=self._transcription_worker,
            args=(transcribe, Path(audio_path)),
            daemon=True,
            name="cherry-transcription",
        )
        thread.start()

    def _transcription_worker(self, transcribe, audio_path: Path) -> None:
        try:
            text = asyncio.run(transcribe(audio_path))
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
        self.pill.set_state(PillState.THINKING if self.agent_running else PillState.IDLE)
        self.overlay.hide()
        if text.strip(" .!,").casefold() in SPOKEN_STOPS:
            self.stop_cherry()
            return
        if self.agent_running:
            self._notice("Still working on the last request. Say stop to cancel it.")
            return
        self.prompt_input.setPlainText(text)
        self.start_turn(text, from_window=self.isVisible(), spoken=True)

    def _transcription_failed(self, error: str) -> None:
        self.voice_button.setEnabled(True)
        self.voice_button.setText("Start voice")
        self.pill.set_state(PillState.IDLE)
        self._notice(f"Voice input failed: {error}", seconds=8)

    def _voice_problem(self, error: str) -> None:
        self._notice(f"Could not speak: {error}", seconds=8)

    def _speaking_changed(self, speaking: bool) -> None:
        if self.agent_running:
            return
        self.pill.set_state(PillState.SPEAKING if speaking else PillState.IDLE)
        if speaking:
            self.stop_button.summon()
        elif not self.point_watcher and not self.drawing:
            self.stop_button.hide()

    def _voice_preferences_changed(self) -> None:
        self.hold_to_talk = HoldToTalk(self.voice_settings.shortcut)
        self.status_label.setText(f"Hold to talk: {LABELS[self.voice_settings.shortcut]}.")

    def _agent_worker(
        self,
        prompt: str,
        permission: ScreenPermission,
        stop: threading.Event,
        attached: tuple[Attachment, ...],
    ) -> None:
        try:
            result = asyncio.run(self.runtime.run(prompt, permission, stop, attached))
        except Exception as error:
            self.agent_signals.failed.emit(str(error) or type(error).__name__)
            return
        self.agent_signals.finished.emit(result)

    def _request_consent(self, request: ConsentRequest) -> bool:
        pending = PendingConsent(request, threading.Event())
        self.agent_signals.consent_requested.emit(pending)
        if not pending.completed.wait(timeout=CONSENT_TIMEOUT_SECONDS):
            return False
        return pending.approved

    def _handle_consent_request(self, pending: PendingConsent) -> None:
        request = pending.request
        arguments = json.dumps(request.arguments, indent=2, ensure_ascii=False)
        if request.covers_task:
            text = (
                f"May CHERRY act on screen for this task?\n\n{request.request}\n\n"
                f"First action: {request.description}\n\n"
                "Press Esc or move the mouse at any time to take over."
            )
        elif request.reason:
            text = (
                "This may delete, send or spend something.\n\n"
                f"{request.reason}\n\nAction: {request.description}\n"
                f"For: {request.request}\n\nAllow this one action?"
            )
        else:
            text = f"Tool: {request.tool.name}\nRisk: {request.tool.risk.value}\n\n{arguments}"
        dialog = QMessageBox(
            QMessageBox.Icon.Question,
            "Approve CHERRY action",
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        dialog.setDefaultButton(QMessageBox.StandardButton.No)
        dialog.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        exclude_from_capture(int(dialog.winId()))
        pending.approved = dialog.exec() == QMessageBox.StandardButton.Yes
        pending.completed.set()

    def _show_drawing(self, result: TurnResult) -> None:
        self.drawing = result
        self._drawing_window = get_active_window()
        self._drawing_deadline = time.monotonic() + DRAWING_SECONDS
        self.desktop.automation.left_button_pressed()  # forget earlier clicks
        self.annotations.draw(result.shapes, result.area)
        self.stop_button.summon()

    def _show_whiteboard(self, result: TurnResult) -> None:
        """Dock on the side away from whatever is being pointed at or boxed."""

        centres = [to_logical(*shape.bounds.center) for shape in result.shapes]
        if result.point:
            centres.append(to_logical(result.point.x, result.point.y))
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if centres:
            screen = QGuiApplication.screenAt(centres[0]) or screen
        area = screen.availableGeometry()
        on_left = bool(centres) and (
            sum(point.x() for point in centres) / len(centres) > area.center().x()
        )
        self.whiteboard.present(result.board, result.text, area, on_left)

    def _next_lesson_step(self) -> None:
        if not self.agent_running:
            self.start_turn("next", from_window=False, spoken=self._spoken)

    def _show_caption(self, text: str) -> None:
        """Sit just above the Stop button, away from the drawings."""

        button = self.stop_button.geometry()
        self.overlay.caption(QPoint(button.center().x(), button.top() - 12), text)

    def _poll_drawing(self) -> None:
        """Drawings belong to one window as it looked; drop them once that changes."""

        if not self.drawing or self.agent_running:
            return
        automation = self.desktop.automation
        active = get_active_window()
        if not active or active.handle != self.drawing.window_handle:
            self.annotations.hide()
        elif active != self._drawing_window and self._drawing_window:
            if active.handle == self._drawing_window.handle:
                self._clear_drawing()  # moved, resized or retitled
                return
            self._drawing_window = active
        elif not self.annotations.isVisible():
            self.annotations.show()
        expired = time.monotonic() > self._drawing_deadline
        if automation.escape_pressed():
            self._clear_marks()  # Esc removes the marks; the instructions stay readable
            return
        if expired:
            self._clear_drawing()
            return
        # With a pointer waiting, its watcher owns the click.
        if (
            not self.point_watcher
            and automation.left_button_pressed()
            and not self._over_cherry()
        ):
            self._clear_drawing()

    def _clear_drawing(self) -> None:
        self.drawing = None
        self.annotations.clear()
        if not self.agent_running and not self.point_watcher:
            self.stop_button.hide()
            self.overlay.hide()

    def _poll_pointed_control(self) -> None:
        self._poll_drawing()
        watcher = self.point_watcher
        if not watcher or self.agent_running:
            return
        automation = self.desktop.automation
        if automation.escape_pressed():
            self._clear_marks()
            return
        active = get_active_window()
        pressed = automation.left_button_pressed()
        state = watcher.update(
            active.handle if active else None,
            pressed,
            automation.cursor_position(),
        )
        if state is PointState.HIDDEN:
            self.overlay.hide()
            return
        if state is PointState.CLICKED:
            label = watcher.point.label
            spoken = self._spoken
            self._clear_pointer()
            self.status_label.setText("Click noticed. Looking at the new screen...")
            QTimer.singleShot(
                500,
                lambda: self.start_turn(
                    f"I clicked the control you pointed at ({label}). What next?",
                    from_window=False,
                    spoken=spoken,
                ),
            )
            return
        if pressed and not self._over_cherry():
            # The user is opening something else: get out of its way.
            self._tag_dismissed = True
            self.overlay.hide()
            self.annotations.clear()
            self.drawing = None
            return
        if not self.overlay.isVisible() and not self._tag_dismissed:
            self.overlay.tag(
                to_logical(watcher.point.x, watcher.point.y), watcher.point.label
            )

    def _over_cherry(self) -> bool:
        """Whether the pointer is on one of CHERRY's own clickable windows."""

        try:
            return process_at(*self.desktop.automation.cursor_position()) == os.getpid()
        except OSError:
            return False

    def _clear_marks(self) -> None:
        """Remove everything drawn on the app, keeping the written instructions."""

        self.point_watcher = None
        self.drawing = None
        self.annotations.clear()
        self.overlay.hide()
        if not self.agent_running and not self.speaker.speaking:
            self.stop_button.hide()

    def _clear_pointer(self) -> None:
        self._clear_marks()
        self.instructions.hide()
        self.offer.hide()
        if not self.agent_running and self.pill.state is PillState.POINTING:
            self.pill.set_state(PillState.IDLE)

    def _agent_progress(self, message: str) -> None:
        self.status_label.setText(message)
        if self.agent_running and not self.isVisible():
            # Bottom of the screen: a bubble at the pointer would cover open menus.
            self._show_caption(message)

    def _agent_finished(self, result: TurnResult) -> None:
        self.agent_running = False
        self.pill.set_state(PillState.IDLE)
        self.stop_button.hide()
        self.run_button.setEnabled(True)
        lines = [result.text]
        if result.executions:
            lines.extend(["", "Executed steps:"])
            for record in result.executions:
                marker = "blocked" if record.blocked else "done"
                lines.append(f"• [{marker}] {record.name}: {record.output}")
        if result.warnings:
            lines.extend(["", "Connector warnings:"])
            lines.extend(f"• {warning}" for warning in result.warnings)
        save_error = getattr(self.memory, "save_error", None)
        if save_error:
            lines.extend(["", f"Memory was not saved to disk: {save_error}"])
        self.response_view.setPlainText("\n".join(lines))
        self.status_label.setText(
            {
                TurnStatus.ANSWERED: f"Answered after {result.steps} action step(s).",
                TurnStatus.PAUSED: "Paused. Say continue to resume.",
                TurnStatus.STEP_LIMIT: "Step limit reached. Say continue to resume.",
            }[result.status]
        )
        self.overlay.hide()
        self._tag_dismissed = False
        if self.voice_settings.should_speak(self._spoken):
            self.speaker.say(without_links(result.text))
        if result.task_done and not result.point:
            self._show_state(PillState.HAPPY, 4)
        point = result.point
        drawn = bool(result.shapes and result.area)
        if drawn:
            self._show_drawing(result)
        if result.board:
            self._show_whiteboard(result)
        links = find_links(result.text)
        if (result.board and links) or (
            not result.board and (point or drawn or links or not self._requested_from_window)
        ):
            # Written instructions sit in a corner away from where the user must click.
            if point:
                away_from = to_logical(point.x, point.y)
            elif drawn:
                away_from = to_logical(*result.shapes[0].bounds.center)
            else:
                away_from = None
            self.instructions.present(
                point.label if point else "CHERRY", result.text, away_from
            )
        else:
            self._restore_window()
            return
        if not point:
            return
        self.pill.set_state(PillState.POINTING)
        spot = to_logical(point.x, point.y)
        self.overlay.tag(spot, point.label)
        if result.task_done:
            # Nothing is left to do, so a click must not start another turn.
            QTimer.singleShot(12_000, self._dismiss_message)
            return
        self.point_watcher = PointWatcher(point, self.desktop.automation.left_button_pressed())
        # Stays up while CHERRY is still waiting for the user's click.
        self.stop_button.summon()

    def _dismiss_message(self) -> None:
        if not self.agent_running and not self.point_watcher:
            self.overlay.hide()

    def _restore_window(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()

    def _agent_failed(self, error: str) -> None:
        self.agent_running = False
        self._clear_pointer()
        self._show_state(PillState.ERROR, 6)
        self.run_button.setEnabled(True)
        self.status_label.setText(f"CHERRY stopped: {error}")
        self.response_view.setPlainText(
            "The request could not be completed.\n\n"
            f"{error}\n\nCheck the model endpoint, API key, and MCP connection."
        )
        self._restore_window()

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

