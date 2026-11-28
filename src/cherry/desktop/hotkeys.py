import ctypes
from collections.abc import Callable
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter
from PySide6.QtWidgets import QApplication

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
VK_SPACE = 0x20
CHERRY_HOTKEY_ID = 0x4A19


class WindowsGlobalHotkey(QAbstractNativeEventFilter):
    """Register Ctrl+Alt+Space and route the native event into Qt's UI thread."""

    def __init__(self, application: QApplication, callback: Callable[[], None]) -> None:
        super().__init__()
        self.application = application
        self.callback = callback
        self.registered = False

    def register(self) -> bool:
        if self.registered:
            return True
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.RegisterHotKey.argtypes = [
            wintypes.HWND,
            ctypes.c_int,
            wintypes.UINT,
            wintypes.UINT,
        ]
        user32.RegisterHotKey.restype = wintypes.BOOL
        modifiers = MOD_CONTROL | MOD_ALT | MOD_NOREPEAT
        self.registered = bool(
            user32.RegisterHotKey(None, CHERRY_HOTKEY_ID, modifiers, VK_SPACE)
        )
        if self.registered:
            self.application.installNativeEventFilter(self)
        return self.registered

    def unregister(self) -> None:
        if not self.registered:
            return
        self.application.removeNativeEventFilter(self)
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.UnregisterHotKey(None, CHERRY_HOTKEY_ID)
        self.registered = False

    def nativeEventFilter(self, event_type, message):  # noqa: N802
        del event_type
        native_message = wintypes.MSG.from_address(int(message))
        if (
            native_message.message == WM_HOTKEY
            and native_message.wParam == CHERRY_HOTKEY_ID
        ):
            self.callback()
            return True, 0
        return False, 0
