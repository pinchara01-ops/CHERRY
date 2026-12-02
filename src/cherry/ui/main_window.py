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
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from cherry.core.board import BoardKind
from cherry.core.models import ScreenPermission
from cherry.core.observation import Rect
from cherry.core.shapes import Shape, ShapeKind
from cherry.core.tools import ToolExecutionRecord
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
from cherry.observability.dashboard import Dashboard
from cherry.observability.telemetry import Kind, Outcome, Telemetry
from cherry.providers.client import ProviderProbeResult, probe_provider
from cherry.providers.elevenlabs import ElevenLabs
from cherry.providers.models import ProviderKind
from cherry.providers.registry import ProviderRegistry
from cherry.providers.transcription import transcribe_audio
from cherry.providers.voice_settings import VoiceSettings
from cherry.runtime import desktop_tools
from cherry.runtime.attachments import Attachment, attach_file, attach_text
from cherry.runtime.companion import CompanionRuntime
from cherry.runtime.links import find_links, is_safe, means_yes
from cherry.runtime.memory import ConversationMemory
from cherry.runtime.notes import Notebook
from cherry.runtime.pipeline import ConsentRequest, TurnResult, TurnStatus
from cherry.runtime.point_watch import PointState, PointWatcher
from cherry.runtime.preferences import Look, Personality, Preferences
from cherry.runtime.shelf import ShelfStore
from cherry.runtime.skills import Skill, SkillBook, SkillStopped, replay
from cherry.runtime.speech import spoken_text
from cherry.scene.viewer import SceneViewer
from cherry.sharing.render import board_picture, screen_picture
from cherry.sharing.room import StudyRoom
from cherry.ui.add_provider_dialog import AddProviderDialog
from cherry.ui.add_server_dialog import AddServerDialog
from cherry.ui.character_tab import CharacterTab
from cherry.ui.companion import Companion
from cherry.ui.cursor_palette import CursorPalette
from cherry.ui.extras import Extras
from cherry.ui.files_tab import FilesTab
from cherry.ui.growing_input import GrowingTextEdit
from cherry.ui.instruction_panel import InstructionPanel
from cherry.ui.memory_dialog import MemoryDialog
from cherry.ui.movable import Positions
from cherry.ui.offer_bubble import OfferBubble
from cherry.ui.pill import CherryPill, PillState
from cherry.ui.room_card import RoomCard
from cherry.ui.speaker import Speaker
from cherry.ui.sticky import StickyBoard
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
    skill_finished = Signal(str)
    classmate_pointed = Signal(float, float)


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
        positions: Positions | None = None,
        notebook: Notebook | None = None,
        skill_book: SkillBook | None = None,
        shelf: ShelfStore | None = None,
        telemetry: Telemetry | None = None,
    ) -> None:
        super().__init__()
        self.telemetry = telemetry or Telemetry()
        self.dashboard = Dashboard(self.telemetry, self._connected_devices)
        # Time spent waiting for the user's yes, which is not CHERRY's latency.
        self._waited = 0.0
        self.positions = positions or Positions()
        self.skill_book = skill_book or SkillBook()
        self._skill_draft: Skill | None = None
        self.registry = registry
        self.provider_registry = provider_registry or ProviderRegistry()
        self._updating_provider_selection = False
        self.overlay = CursorCompanionOverlay()
        self.annotations = AnnotationOverlay()
        self.whiteboard = Whiteboard(self.positions)
        self.whiteboard.next_requested.connect(self._next_lesson_step)
        self.scene_viewer = SceneViewer()
        self._scene_board = None  # the newest 3D scene, kept for the Open 3D view button
        self.whiteboard.scene_requested.connect(self.open_scene)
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
        self.stop_button = StopButton(self.positions)
        self.stop_button.clicked.connect(self.stop_cherry)
        self.stop_button.moved.connect(self._follow_stop_button)
        self.notes = StickyBoard(notebook or Notebook(), self)
        self.notes.rang.connect(self._reminder_rang)
        self.agent_signals.skill_finished.connect(self._skill_finished)
        self.agent_signals.classmate_pointed.connect(self._classmate_pointed)
        self.room = StudyRoom(self.agent_signals.classmate_pointed.emit)
        self.room_card = RoomCard(self.positions)
        self.room_card.close_requested.connect(self.close_study_room)
        self.remote_marks = AnnotationOverlay()
        self._shared_area: Rect | None = None
        self.focused = False
        # Pictures waiting to go with the next request.
        self.attached_images: tuple[str, ...] = ()
        self.extras = Extras(
            self.room,
            shelf or ShelfStore(),
            self.positions,
            notice=self._notice,
            ask=self._ask_with,
            screen_area=lambda: self._shared_area,
            focus_changed=self._focus_changed,
            record=self._record_action,
            parent=self,
        )
        self.room_card.ghosts_toggled.connect(self.extras.set_ghosts)
        self.room_card.explain_requested.connect(self.extras.explain_mark)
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
            on_tool=self._record_tool,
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
        self.instructions = InstructionPanel(self.positions)
        # Whether this conversation is being spoken, so follow-ups are spoken too.
        self._spoken = False
        self._tag_dismissed = False
        # Dropped items waiting to go with the next request.
        self.attached: list[Attachment] = []
        self._pill_store = pill_store
        self.pill = self._make_presence()
        self.instructions.open_requested.connect(self.open_link)
        self.offer = OfferBubble(self.positions)
        self.skill_offer = OfferBubble(self.positions, "skill-offer", "Save skill")
        self.skill_offer.accepted.connect(self._save_skill_draft)
        self.skill_offer.declined.connect(self._refuse_skill_draft)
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
        self.reminder_timer = QTimer(self)
        self.reminder_timer.timeout.connect(self._check_reminders)
        self.reminder_timer.start(5000)
        self.notes.show_all()
        self.extras.pointer_position = lambda: self.desktop.automation.cursor_position()
        self.extras.set_shield(self.preferences.flow_shield)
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

        self.prompt_input = GrowingTextEdit()
        self.prompt_input.setPlaceholderText(
            "Ask a question, say next, or tell CHERRY what to do..."
        )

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

        extra_row = QHBoxLayout()
        note_button = QPushButton("New sticky note")
        note_button.clicked.connect(self.new_note)
        self.notes_button = QPushButton("Show notes")
        self.notes_button.clicked.connect(self.notes.show_all)
        hide_notes_button = QPushButton("Hide notes")
        hide_notes_button.clicked.connect(self.notes.hide_all)
        skills_button = QPushButton("Skills")
        skills_menu = QMenu(skills_button)
        skills_menu.aboutToShow.connect(lambda: self._fill_skills_menu(skills_menu))
        skills_button.setMenu(skills_menu)
        self.room_button = QPushButton("Open study room")
        self.room_button.clicked.connect(self.toggle_study_room)
        for widget in (
            note_button,
            self.notes_button,
            hide_notes_button,
            skills_button,
            self.room_button,
        ):
            extra_row.addWidget(widget)
        extra_row.addStretch()

        more_row = QHBoxLayout()
        for text, action in (
            ("Gravity shelf", lambda: self.extras.toggle_shelf()),
            ("New live portal", lambda: self.extras.new_portal()),
            ("Watch a classmate's portal", lambda: self.extras.watch_room()),
        ):
            button = QPushButton(text)
            button.clicked.connect(action)
            more_row.addWidget(button)
        self.shield_input = QCheckBox("Flow shield")
        self.shield_input.setToolTip(
            "After 90 seconds of steady work, frost the screen edges and hold CHERRY's "
            "reminders, offers and classmate sketches until you pause."
        )
        self.shield_input.setChecked(self.preferences.flow_shield)
        self.shield_input.toggled.connect(self._shield_toggled)
        more_row.addWidget(self.shield_input)
        dashboard_button = QPushButton("Live dashboard")
        dashboard_button.setToolTip("Actions, errors, latency and connected devices, live.")
        dashboard_button.clicked.connect(self.open_dashboard)
        more_row.addWidget(dashboard_button)
        more_row.addStretch()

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
        layout.addLayout(extra_row)
        layout.addLayout(more_row)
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
        skill = self.skill_book.named(prompt)
        if skill:
            self.run_skill(skill)
            return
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
        images, self.attached_images = self.attached_images, ()
        self.run_button.setEnabled(False)
        self.response_view.clear()
        self.status_label.setText("Looking at the screen...")
        self._return_to_target(from_window)
        self.hide()
        thread = threading.Thread(
            target=self._agent_worker,
            args=(prompt, permission, self._stop_requested, attached, images),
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

        self._record_action("stop pressed")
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
        self._record_action("new task")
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
        menu.addAction("Live dashboard", self.open_dashboard)
        menu.addAction("Share dashboard link", self.share_dashboard)
        menu.addAction("Gravity shelf", self.extras.toggle_shelf)
        menu.addAction("New live portal", self.extras.new_portal)
        menu.addAction("Watch a classmate's portal", self.extras.watch_room)
        shield = menu.addAction("Flow shield")
        shield.setCheckable(True)
        shield.setChecked(self.shield_input.isChecked())
        shield.toggled.connect(self.shield_input.setChecked)
        menu.addSeparator()
        menu.addAction("New sticky note", self.new_note)
        menu.addAction("Show sticky notes", self.notes.show_all)
        menu.addAction("Hide sticky notes", self.notes.hide_all)
        self._fill_skills_menu(menu.addMenu("Skills"))
        menu.addAction(
            "Close study room" if self.room.open else "Open study room",
            self.toggle_study_room,
        )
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
        self._record_action("link opened")
        self.instructions.dismiss_link()
        self.status_label.setText("Opened the link in your browser.")

    def _poll_stuck(self) -> None:
        if (
            not self.preferences.offer_help
            or self.focused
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
        anchor = self._caption_anchor() or QPoint(area.center().x(), area.bottom() - 76)
        self.overlay.caption(anchor, message)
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
        started = time.perf_counter()
        try:
            text = asyncio.run(transcribe(audio_path))
        except Exception as error:
            self.telemetry.record(
                Kind.VOICE,
                "transcribe",
                Outcome.ERROR,
                (time.perf_counter() - started) * 1000,
                type(error).__name__,
            )
            self.agent_signals.transcription_failed.emit(
                str(error) or type(error).__name__
            )
        else:
            self.telemetry.record(
                Kind.VOICE,
                "transcribe",
                milliseconds=(time.perf_counter() - started) * 1000,
            )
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
        self.telemetry.record(Kind.VOICE, "speak", Outcome.ERROR)
        self._notice(f"Could not speak: {error}", seconds=8)

    def _speaking_changed(self, speaking: bool) -> None:
        if speaking:
            self.telemetry.record(Kind.VOICE, "speak")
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
        images: tuple[str, ...] = (),
    ) -> None:
        self._waited = 0.0
        started = time.perf_counter()

        def elapsed() -> float:
            return (time.perf_counter() - started - self._waited) * 1000

        try:
            extra = (images,) if images else ()
            result = asyncio.run(
                self.runtime.run(prompt, permission, stop, attached, *extra)
            )
        except Exception as error:
            self.telemetry.record(
                Kind.REQUEST, "request", Outcome.ERROR, elapsed(), type(error).__name__
            )
            self.agent_signals.failed.emit(str(error) or type(error).__name__)
            return
        paused = result.status is TurnStatus.PAUSED
        self.telemetry.record(
            Kind.REQUEST, "request", Outcome.BLOCKED if paused else Outcome.OK, elapsed()
        )
        self.agent_signals.finished.emit(result)

    def _request_consent(self, request: ConsentRequest) -> bool:
        pending = PendingConsent(request, threading.Event())
        self.agent_signals.consent_requested.emit(pending)
        asked = time.perf_counter()
        answered = pending.completed.wait(timeout=CONSENT_TIMEOUT_SECONDS)
        self._waited += time.perf_counter() - asked
        approved = answered and pending.approved
        self.telemetry.record(
            Kind.ACTION, "consent", Outcome.OK if approved else Outcome.BLOCKED
        )
        return approved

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
        elif request.tool.name == desktop_tools.LOOK:
            handle = request.arguments.get("window_handle")
            name = next(
                (
                    f"{window.title or 'Untitled'}  ({window.executable_name})"
                    for window in self.desktop.list_windows()
                    if window.handle == handle
                ),
                "another window",
            )
            text = (
                f"May CHERRY look at this other window?\n\n{name}\n\n"
                "A picture of it is sent to your model provider."
            )
        elif request.tool.name == "reel_edit":
            clips = "\n".join(str(item) for item in request.arguments.get("clips", []))
            words = request.arguments.get("text") or "(no on-screen text)"
            text = (
                f"May CHERRY edit a video from these files?\n\n{clips}\n\n"
                f"On-screen text: {words}\n\nCHERRY adds a 'CHERRY Reel' script to "
                "DaVinci Resolve. Running it saves your open project, builds the edit in a "
                "new one and renders to a 'cherry-edits' folder. Your originals are not "
                "changed."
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
        if result.board.kind is BoardKind.SCENE:
            self._scene_board = result.board
            if self.scene_viewer.link:  # a page is already open: it picks up the new scene
                self.scene_viewer.present(result.board)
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
            self.speaker.stop()  # they are already doing it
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
            self.speaker.stop()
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
        self._add_stickies(result)
        self._share(result)
        self._notice_repeats(result)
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
            self.speaker.say(
                spoken_text(
                    result.text,
                    instruction=bool(result.point and not result.task_done),
                    lesson=bool(result.board),
                )
            )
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

    # --- sticky notes ---

    def new_note(self) -> None:
        try:
            widget = self.notes.add("New note")
        except ValueError as error:
            self._notice(str(error))
            return
        self._record_action("note added")
        widget.activateWindow()
        widget.editor.setFocus()
        widget.editor.selectAll()

    def _add_stickies(self, result: TurnResult) -> None:
        for text, minutes in result.stickies:
            try:
                self.notes.add(text, minutes)
            except ValueError as error:
                self._notice(str(error))
                return

    def _reminder_rang(self, text: str) -> None:
        self._record_action("reminder rang")
        self._notice(f"Reminder: {text[:200]}", seconds=15)
        if self.voice_settings.should_speak(False):
            self.speaker.say(f"Reminder. {text[:200]}")

    # --- skills ---

    def _notice_repeats(self, result: TurnResult) -> None:
        if not result.flow:
            return
        draft = self.skill_book.record(result.flow)
        if not draft:
            return
        self._skill_draft = draft
        if not self.focused:
            self._offer_skill()

    def _offer_skill(self) -> None:
        draft = self._skill_draft
        if not draft:
            return
        steps = ", then ".join(step.describe() for step in draft.steps)
        self.skill_offer.offer(
            f"You have done this a few times: {steps[:220]}. Save it as a skill? "
            "It then runs without using the model.",
            self.pill.geometry(),
        )

    def _save_skill_draft(self) -> None:
        draft, self._skill_draft = self._skill_draft, None
        if not draft:
            return
        name, accepted = QInputDialog.getText(
            None, "Save skill", "Name it (you can type or say this to run it):", text=draft.name
        )
        if accepted and name.strip():
            draft.name = name.strip()[:60]
            self.skill_book.add(draft)
            self._notice(f"Saved. Say or type: run {draft.name}", seconds=8)

    def _refuse_skill_draft(self) -> None:
        if self._skill_draft:
            self.skill_book.refuse(self._skill_draft)
            self._skill_draft = None

    def _fill_skills_menu(self, menu: QMenu) -> None:
        menu.clear()
        if not self.skill_book.skills:
            empty = menu.addAction("None yet: CHERRY offers one when you repeat a task")
            empty.setEnabled(False)
            return
        for skill in self.skill_book.skills:
            menu.addAction(f"Run: {skill.name}", lambda skill=skill: self.run_skill(skill))
        delete = menu.addMenu("Delete a skill")
        for skill in self.skill_book.skills:
            delete.addAction(skill.name, lambda skill=skill: self._delete_skill(skill))

    def _delete_skill(self, skill: Skill) -> None:
        answer = QMessageBox.question(None, "Delete skill", f"Delete the skill '{skill.name}'?")
        if answer == QMessageBox.StandardButton.Yes:
            self.skill_book.remove(skill)

    def _confirm_skill(self, skill: Skill) -> dict[int, str] | None:
        """Show the steps and collect any text that changes. None means cancelled."""

        if ScreenPermission(self.permission_input.currentData()) is not ScreenPermission.ASK:
            self._notice("Allow CHERRY to act on screen before running a skill.")
            return None
        steps = "\n".join(f"{n}. {step.describe()}" for n, step in enumerate(skill.steps, 1))
        answer = QMessageBox.question(
            None,
            "Run skill",
            f"Run '{skill.name}' in {skill.application}?\n\n{steps}\n\n"
            "Press Esc or move the mouse at any time to take over.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return None
        texts: dict[int, str] = {}
        for number, step in enumerate(skill.steps, 1):
            if step.ask_text:
                text, accepted = QInputDialog.getText(
                    None, skill.name, f"Step {number}: what should I type?"
                )
                if not accepted:
                    return None
                texts[number] = text
        return texts

    def run_skill(self, skill: Skill) -> None:
        if self.agent_running:
            return
        texts = self._confirm_skill(skill)
        if texts is None:
            return
        self._clear_pointer()
        self.agent_running = True
        self._stop_requested = stop = threading.Event()
        self.stop_button.summon()
        self.pill.set_state(PillState.THINKING)
        self.run_button.setEnabled(False)
        self._return_to_target(True)
        self.hide()

        def confirm(description: str, reason: str) -> bool:
            return self._request_consent(
                ConsentRequest(
                    None,
                    {},
                    description,
                    skill.name,
                    f"Skill: {skill.name}",
                    covers_task=False,
                    reason=reason,
                )
            )

        def work() -> None:
            started = time.perf_counter()
            outcome = Outcome.OK
            try:
                done = replay(
                    skill,
                    self.desktop,
                    texts,
                    confirm=confirm,
                    stopped=stop.is_set,
                    progress=self.agent_signals.progress.emit,
                )
                message = f"Skill '{skill.name}' finished {done} steps without using the model."
            except SkillStopped as reason:
                outcome = Outcome.BLOCKED
                message = f"Skill '{skill.name}' stopped: {reason}."
            except Exception as error:
                outcome = Outcome.ERROR
                message = f"Skill '{skill.name}' failed: {str(error) or type(error).__name__}"
            self.telemetry.record(
                Kind.SKILL, "replay", outcome, (time.perf_counter() - started) * 1000
            )
            self.agent_signals.skill_finished.emit(message)

        thread = threading.Thread(target=work, daemon=True, name="cherry-skill")
        QTimer.singleShot(200, lambda: thread.start())

    def _skill_finished(self, message: str) -> None:
        self.agent_running = False
        self.pill.set_state(PillState.IDLE)
        self.stop_button.hide()
        self.run_button.setEnabled(True)
        self.response_view.setPlainText(message)
        self._notice(message, seconds=8)

    # --- study room ---

    def toggle_study_room(self) -> None:
        if self.room.open:
            self.close_study_room()
            return
        answer = QMessageBox.question(
            None,
            "Open study room",
            "People on the same Wi-Fi or network who have the link can watch, until you "
            "close the room:\n\n"
            "- CHERRY's whiteboard and its written explanation\n"
            "- a picture of the window CHERRY highlights or points at\n\n"
            "They can tap that picture to point at a spot. They cannot control this "
            "computer. The connection is not encrypted, so use a network you trust.\n\n"
            "Windows may ask whether to allow CHERRY on the network; that is your choice.\n\n"
            "Open the room?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            link = self.room.start()
        except OSError as error:
            self._notice(f"Could not open the room: {error}", seconds=8)
            return
        self._record_action("study room opened")
        self.room_card.present(link)
        self.room_card.copy()
        self.room_button.setText("Close study room")
        self._notice("Study room open. The link is copied; paste it to your classmate.", 8)

    def close_study_room(self) -> None:
        if self.room.open:
            self._record_action("study room closed")
        self.room.stop()
        self.room_card.hide()
        self.remote_marks.clear()
        self._shared_area = None
        self.extras.room_closed()
        self.room_card.ghost_button.setChecked(False)
        self.room_button.setText("Open study room")
        self.status_label.setText("Study room closed.")

    def _share(self, result: TurnResult) -> None:
        if not self.room.open:
            return
        changes: dict[str, str | None] = {}
        if result.board:
            changes["board"] = board_picture(result.board)
        if result.screen_image and result.area:
            point = result.point
            changes["screen"] = screen_picture(
                result.screen_image,
                result.area,
                result.shapes,
                (point.x, point.y, point.label) if point else None,
            )
            self._shared_area = result.area
        # Only answers that came with a drawing are shared; other chat stays private.
        if changes:
            changes["caption"] = result.text
            self.room.publish(**changes)

    def _classmate_pointed(self, x: float, y: float) -> None:
        area = self._shared_area
        if not area or self.focused:
            return
        px = area.left + round(x * area.width)
        py = area.top + round(y * area.height)
        shape = Shape(ShapeKind.CIRCLE, "Classmate", Rect(px - 26, py - 26, px + 26, py + 26))
        self.remote_marks.draw((shape,), area)
        shown = self._remote_ping = object()
        QTimer.singleShot(
            5000,
            lambda: self.remote_marks.clear() if shown is self._remote_ping else None,
        )

    # --- observability ---

    def _record_action(self, name: str) -> None:
        self.telemetry.record(Kind.ACTION, name)

    def _record_tool(self, record: ToolExecutionRecord) -> None:
        if record.failed:
            outcome = Outcome.ERROR
        else:
            outcome = Outcome.BLOCKED if record.blocked else Outcome.OK
        self.telemetry.record(Kind.TOOL, record.name, outcome, record.milliseconds)

    def _connected_devices(self) -> list[dict]:
        """Called from the dashboard's thread: reads only thread-safe state."""

        host = [{"name": "This computer", "role": "host"}]
        return host + [
            {"name": f"Device {address}", "role": "study room viewer"}
            for address in self.room.viewers()
        ]

    def open_scene(self) -> None:
        """Open the newest 3D scene in the browser; it is served to this computer only."""

        board = self._scene_board
        if not board:
            return
        try:
            link = self.scene_viewer.present(board)
        except OSError as error:
            self._notice(f"Could not start the 3D view: {error}", seconds=8)
            return
        QDesktopServices.openUrl(QUrl(link))

    def open_dashboard(self) -> None:
        try:
            link = self.dashboard.start()
        except OSError as error:
            self._notice(f"Could not start the dashboard: {error}", seconds=8)
            return
        QDesktopServices.openUrl(QUrl(link))
        self._notice(f"Live dashboard: {link}", seconds=8)

    def share_dashboard(self) -> None:
        """A read-only link for other devices on this network; asks first."""

        if self.dashboard.shared_link:
            self.dashboard.unshare()
            self._notice("Dashboard sharing is off.", seconds=6)
            return
        answer = QMessageBox.question(
            self, "Share dashboard",
            "Anyone on this network who has the link can watch counts, errors and timings "
            "(never requests, replies or screen text). Choosing this again turns it off.\n\n"
            "Share it?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.dashboard.start()
            link = self.dashboard.share()
        except OSError as error:
            self._notice(f"Could not share the dashboard: {error}", seconds=8)
            return
        QGuiApplication.clipboard().setText(link)
        self._notice(f"Link copied: {link}", seconds=12)

    # --- shelf, portals and flow ---

    def _ask_with(
        self,
        prompt: str,
        attached: Attachment | None = None,
        images: tuple[str, ...] = (),
    ) -> None:
        if self.agent_running:
            self._notice("Still working on the last request. Stop it or wait.")
            return
        if attached:
            self.attached = [attached]
        self.attached_images = tuple(images)
        self.prompt_input.setPlainText(prompt)
        self.start_turn(prompt, from_window=self.isVisible())

    def _shield_toggled(self, on: bool) -> None:
        self.preferences.flow_shield = on
        self.preferences.save()
        self.extras.set_shield(on)

    def _focus_changed(self, focused: bool) -> None:
        self.focused = focused
        if focused:
            self.offer.hide()
            self.skill_offer.hide()
        else:
            self._check_reminders()
            self._offer_skill()

    def _check_reminders(self) -> None:
        # A reminder waits for a pause, but never more than ten minutes.
        self.notes.check_reminders(600 if self.focused else 0)

    # --- captions ---

    def _caption_anchor(self) -> QPoint | None:
        """Above the Stop button, wherever the user has dragged it."""

        if self.stop_button.isVisible():
            button = self.stop_button.geometry()
        else:
            place = self.stop_button.mover.chosen
            if place is None:
                return None
            button = self.stop_button.geometry()
            button.moveTopLeft(place)
        return QPoint(button.center().x(), button.top() - 12)

    def _follow_stop_button(self) -> None:
        if self.agent_running and self.overlay.isVisible():
            self._show_caption(self.overlay.label)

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

