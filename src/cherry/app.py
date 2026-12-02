import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from cherry.desktop.hotkeys import WindowsGlobalHotkey
from cherry.files.access import SharedFolders
from cherry.integrations.registry import McpRegistry
from cherry.observability.telemetry import Telemetry
from cherry.providers.registry import ProviderRegistry
from cherry.providers.voice_settings import VoiceSettings
from cherry.runtime.memory import PersistentMemory
from cherry.runtime.notes import Notebook
from cherry.runtime.preferences import Preferences
from cherry.runtime.shelf import ShelfStore
from cherry.runtime.skills import SkillBook
from cherry.ui.main_window import CherryMainWindow
from cherry.ui.movable import Positions
from cherry.ui.pill import default_pill_path


def _cherry_icon() -> QIcon:
    pixmap = QPixmap(64, 64)
    pixmap.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor("#dc3f68"))
    painter.setPen(QColor("#fff4ec"))
    painter.drawEllipse(5, 5, 54, 54)
    painter.setPen(QColor("#fff4ec"))
    font = painter.font()
    font.setBold(True)
    font.setPixelSize(34)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "C")
    painter.end()
    return QIcon(pixmap)


def run() -> int:
    application = QApplication(sys.argv)
    application.setApplicationName("CHERRY")
    application.setQuitOnLastWindowClosed(False)
    application.setWindowIcon(_cherry_icon())

    registry = McpRegistry()
    provider_registry = ProviderRegistry()
    window = CherryMainWindow(
        registry,
        provider_registry,
        PersistentMemory(),
        VoiceSettings.persistent(),
        SharedFolders.persistent(),
        default_pill_path(),
        Preferences.persistent(),
        Positions.persistent(),
        Notebook.persistent(),
        SkillBook.persistent(),
        ShelfStore.persistent(),
        Telemetry.persistent(),
    )
    application.aboutToQuit.connect(window.room.stop)
    application.aboutToQuit.connect(window.dashboard.stop)
    application.aboutToQuit.connect(window.scene_viewer.stop)
    window.pill.summon()
    hotkey = WindowsGlobalHotkey(application, window.summon_cursor_palette)
    hotkey_registered = hotkey.register()
    application.aboutToQuit.connect(hotkey.unregister)
    if not hotkey_registered:
        window.status_label.setText(
            "Ctrl+Alt+Space is already in use. Open CHERRY from the tray instead."
        )

    tray = QSystemTrayIcon(_cherry_icon(), application)
    tray.setToolTip("CHERRY")
    tray_menu = QMenu()
    show_action = QAction("Open CHERRY", tray_menu)
    show_action.triggered.connect(window.show)
    summon_action = QAction("Summon beside cursor   Ctrl+Alt+Space", tray_menu)
    summon_action.triggered.connect(window.summon_cursor_palette)
    quit_action = QAction("Quit", tray_menu)
    quit_action.triggered.connect(application.quit)
    tray_menu.addAction(show_action)
    tray_menu.addAction(summon_action)
    tray_menu.addSeparator()
    tray_menu.addAction(quit_action)
    tray.setContextMenu(tray_menu)
    tray.activated.connect(
        lambda reason: window.show()
        if reason == QSystemTrayIcon.ActivationReason.Trigger
        else None
    )
    tray.show()

    window.show()
    return application.exec()

