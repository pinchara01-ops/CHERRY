import ctypes
import time
from collections.abc import Sequence
from ctypes import wintypes

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
VK_LBUTTON = 0x01
VK_ESCAPE = 0x1B
SW_RESTORE = 9

VIRTUAL_KEYS = {
    "backspace": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "shift": 0x10,
    "ctrl": 0x11,
    "alt": 0x12,
    "escape": 0x1B,
    "space": 0x20,
    "pageup": 0x21,
    "pagedown": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "delete": 0x2E,
}
VIRTUAL_KEYS.update({f"f{number}": 0x6F + number for number in range(1, 13)})


class KeyboardInput(ctypes.Structure):
    _fields_ = [
        ("virtual_key", wintypes.WORD),
        ("scan_code", wintypes.WORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("extra_info", wintypes.WPARAM),
    ]


class MouseInput(ctypes.Structure):
    _fields_ = [
        ("x", wintypes.LONG),
        ("y", wintypes.LONG),
        ("mouse_data", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("extra_info", wintypes.WPARAM),
    ]


class HardwareInput(ctypes.Structure):
    _fields_ = [
        ("message", wintypes.DWORD),
        ("parameter_low", wintypes.WORD),
        ("parameter_high", wintypes.WORD),
    ]


class InputUnion(ctypes.Union):
    _fields_ = [
        ("mouse", MouseInput),
        ("keyboard", KeyboardInput),
        ("hardware", HardwareInput),
    ]


class Input(ctypes.Structure):
    _anonymous_ = ("value",)
    _fields_ = [("type", wintypes.DWORD), ("value", InputUnion)]


class WindowsAutomation:
    def __init__(self) -> None:
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)

    def activate_window(self, handle: int) -> None:
        if self.user32.GetForegroundWindow() == handle:
            return
        if self.user32.IsIconic(handle):
            self.user32.ShowWindow(handle, SW_RESTORE)
        if not self.user32.SetForegroundWindow(handle) and not self._focus_after_alt(handle):
            raise RuntimeError(
                "Windows did not allow CHERRY to focus the target application. "
                "Bring it to the foreground and retry."
            )
        time.sleep(0.08)

    def _focus_after_alt(self, handle: int) -> bool:
        """Windows only lets the process that sent the latest input change focus."""

        alt = VIRTUAL_KEYS["alt"]
        self._send_keyboard(alt, 0, 0)
        self._send_keyboard(alt, 0, KEYEVENTF_KEYUP)
        return bool(self.user32.SetForegroundWindow(handle))

    def cursor_position(self) -> tuple[int, int]:
        point = wintypes.POINT()
        if not self.user32.GetCursorPos(ctypes.byref(point)):
            raise ctypes.WinError(ctypes.get_last_error())
        return point.x, point.y

    def left_button_pressed(self) -> bool:
        """True if the button is down now or was clicked since the previous call.

        A quick click can begin and end between two polls, so the held state is not enough.
        """

        return bool(self.user32.GetAsyncKeyState(VK_LBUTTON) & 0x8001)

    def escape_pressed(self) -> bool:
        """True if Esc is down now or was pressed since the previous call."""

        return bool(self.user32.GetAsyncKeyState(VK_ESCAPE) & 0x8001)

    def move_cursor(self, x: int, y: int) -> None:
        if not self.user32.SetCursorPos(x, y):
            raise ctypes.WinError(ctypes.get_last_error())

    def click(self, button: str, count: int, x: int | None, y: int | None) -> None:
        if (x is None) != (y is None):
            raise ValueError("x and y must be supplied together")
        if x is not None and y is not None:
            self.move_cursor(x, y)
        flags = {
            "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
            "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
            "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
        }
        if button not in flags:
            raise ValueError(f"Unsupported mouse button: {button}")
        down, up = flags[button]
        for _ in range(count):
            self.user32.mouse_event(down, 0, 0, 0, 0)
            self.user32.mouse_event(up, 0, 0, 0, 0)

    def type_text(self, text: str) -> None:
        code_units = memoryview(text.encode("utf-16-le")).cast("H")
        for code_unit in code_units:
            self._send_keyboard(0, int(code_unit), KEYEVENTF_UNICODE)
            self._send_keyboard(0, int(code_unit), KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)

    def press_keys(self, keys: Sequence[str]) -> None:
        virtual_keys = [self._virtual_key(key) for key in keys]
        for virtual_key in virtual_keys:
            self._send_keyboard(virtual_key, 0, 0)
        for virtual_key in reversed(virtual_keys):
            self._send_keyboard(virtual_key, 0, KEYEVENTF_KEYUP)

    def _virtual_key(self, key: str) -> int:
        normalized = key.casefold()
        if normalized in VIRTUAL_KEYS:
            return VIRTUAL_KEYS[normalized]
        if len(key) == 1 and key.isascii() and key.isalnum():
            return ord(key.upper())
        raise ValueError(f"Unsupported key: {key}")

    def _send_keyboard(self, virtual_key: int, scan_code: int, flags: int) -> None:
        event = Input(
            type=1,
            keyboard=KeyboardInput(
                virtual_key=virtual_key,
                scan_code=scan_code,
                flags=flags,
                time=0,
                extra_info=0,
            ),
        )
        sent = self.user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(Input))
        if sent != 1:
            raise ctypes.WinError(ctypes.get_last_error())
