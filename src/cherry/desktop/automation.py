import ctypes
import json
import time
from collections.abc import Callable, Sequence
from ctypes import wintypes
from typing import Any

from cherry.core.models import ToolRisk
from cherry.core.tools import ToolDefinition
from cherry.desktop.windows import ActiveWindow, get_active_window, list_visible_windows

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040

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


GuideCallback = Callable[[int, int, str], None]


def desktop_tool_definitions() -> list[ToolDefinition]:
    empty_object = {"type": "object", "properties": {}, "additionalProperties": False}
    coordinate_properties = {
        "x": {"type": "integer", "description": "Absolute screen X coordinate."},
        "y": {"type": "integer", "description": "Absolute screen Y coordinate."},
    }
    return [
        ToolDefinition(
            name="desktop_get_active_window",
            description=(
                "Read the foreground Windows application, executable name, and window title. "
                "Use this to verify which app will receive subsequent desktop actions."
            ),
            input_schema=empty_object,
            risk=ToolRisk.READ,
            source="desktop",
            trusted=True,
        ),
        ToolDefinition(
            name="desktop_get_cursor_position",
            description="Read the current mouse pointer's absolute screen coordinates.",
            input_schema=empty_object,
            risk=ToolRisk.READ,
            source="desktop",
            trusted=True,
        ),
        ToolDefinition(
            name="desktop_list_windows",
            description=(
                "List visible top-level Windows applications and their exact window handles. "
                "Use this when the requested application is not currently active."
            ),
            input_schema=empty_object,
            risk=ToolRisk.READ,
            source="desktop",
            trusted=True,
        ),
        ToolDefinition(
            name="desktop_activate_window",
            description=(
                "Activate a visible window using an exact handle returned by a fresh "
                "desktop_list_windows call."
            ),
            input_schema={
                "type": "object",
                "properties": {"window_handle": {"type": "integer", "minimum": 1}},
                "required": ["window_handle"],
                "additionalProperties": False,
            },
            risk=ToolRisk.WRITE,
            source="desktop",
            trusted=True,
        ),
        ToolDefinition(
            name="desktop_guide_pointer",
            description=(
                "Move the user's real Windows pointer to screen coordinates and show a nearby "
                "instruction label without clicking. Use only to guide the user to a visible "
                "control."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    **coordinate_properties,
                    "label": {
                        "type": "string",
                        "description": "Short instruction shown beside the pointer.",
                    },
                },
                "required": ["x", "y", "label"],
                "additionalProperties": False,
            },
            risk=ToolRisk.GUIDE,
            source="desktop",
            trusted=True,
        ),
        ToolDefinition(
            name="desktop_move_cursor",
            description="Move the real Windows mouse pointer to absolute screen coordinates.",
            input_schema={
                "type": "object",
                "properties": coordinate_properties,
                "required": ["x", "y"],
                "additionalProperties": False,
            },
            risk=ToolRisk.WRITE,
            source="desktop",
            trusted=True,
        ),
        ToolDefinition(
            name="desktop_click",
            description=(
                "Click the Windows mouse. Optionally move to x and y first. Use only after "
                "checking the active app and when the requested target is unambiguous."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    **coordinate_properties,
                    "button": {
                        "type": "string",
                        "enum": ["left", "right", "middle"],
                    },
                    "count": {"type": "integer", "minimum": 1, "maximum": 3},
                },
                "required": ["button", "count"],
                "additionalProperties": False,
            },
            risk=ToolRisk.WRITE,
            source="desktop",
            trusted=True,
        ),
        ToolDefinition(
            name="desktop_type_text",
            description=(
                "Type Unicode text into the currently focused Windows control. This does not "
                "press Enter. Verify the active app before using it."
            ),
            input_schema={
                "type": "object",
                "properties": {"text": {"type": "string", "maxLength": 4000}},
                "required": ["text"],
                "additionalProperties": False,
            },
            risk=ToolRisk.WRITE,
            source="desktop",
            trusted=True,
        ),
        ToolDefinition(
            name="desktop_press_keys",
            description=(
                "Press a keyboard key or shortcut in the active app. Supply keys in press order, "
                "for example ['ctrl', 's'] or ['escape']."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "keys": {
                        "type": "array",
                        "items": {"type": "string"},
                        "minItems": 1,
                        "maxItems": 4,
                    }
                },
                "required": ["keys"],
                "additionalProperties": False,
            },
            risk=ToolRisk.WRITE,
            source="desktop",
            trusted=True,
        ),
    ]


class WindowsAutomation:
    def __init__(
        self,
        guide_callback: GuideCallback | None = None,
        target_window_handle: int | None = None,
    ) -> None:
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.guide_callback = guide_callback or (lambda _x, _y, _label: None)
        self.target_window_handle = target_window_handle

    def focus_target(self) -> None:
        if not self.target_window_handle:
            return
        if self.user32.GetForegroundWindow() == self.target_window_handle:
            return
        self.user32.ShowWindow(self.target_window_handle, 9)
        if not self.user32.SetForegroundWindow(self.target_window_handle):
            raise RuntimeError(
                "Windows did not allow CHERRY to focus the target application. "
                "Bring it to the foreground and retry."
            )
        time.sleep(0.08)

    def activate_window(self, handle: int) -> None:
        self.target_window_handle = handle
        self.focus_target()

    def cursor_position(self) -> tuple[int, int]:
        point = wintypes.POINT()
        if not self.user32.GetCursorPos(ctypes.byref(point)):
            raise ctypes.WinError(ctypes.get_last_error())
        return point.x, point.y

    def move_cursor(self, x: int, y: int) -> None:
        self.focus_target()
        if not self.user32.SetCursorPos(x, y):
            raise ctypes.WinError(ctypes.get_last_error())

    def click(self, button: str, count: int, x: int | None, y: int | None) -> None:
        self.focus_target()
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
        self.focus_target()
        code_units = memoryview(text.encode("utf-16-le")).cast("H")
        for code_unit in code_units:
            self._send_keyboard(0, int(code_unit), KEYEVENTF_UNICODE)
            self._send_keyboard(0, int(code_unit), KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)

    def press_keys(self, keys: Sequence[str]) -> None:
        self.focus_target()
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


class DesktopToolExecutor:
    def __init__(
        self,
        automation: WindowsAutomation,
        window_provider: Callable[[], list[ActiveWindow]] = list_visible_windows,
    ) -> None:
        self.automation = automation
        self.window_provider = window_provider

    async def execute(self, tool: ToolDefinition, arguments: dict[str, Any]) -> str:
        if tool.name == "desktop_get_active_window":
            active = get_active_window()
            if not active:
                return json.dumps({"active_window": None})
            return json.dumps(
                {
                    "executable": active.executable_name,
                    "title": active.title,
                    "process_id": active.process_id,
                },
                ensure_ascii=False,
            )
        if tool.name == "desktop_get_cursor_position":
            x, y = self.automation.cursor_position()
            return json.dumps({"x": x, "y": y})
        if tool.name == "desktop_list_windows":
            return json.dumps(
                [
                    {
                        "window_handle": window.handle,
                        "executable": window.executable_name,
                        "title": window.title,
                        "bounds": [window.left, window.top, window.right, window.bottom],
                    }
                    for window in self.window_provider()
                ],
                ensure_ascii=False,
            )
        if tool.name == "desktop_activate_window":
            handle = int(arguments["window_handle"])
            match = next(
                (window for window in self.window_provider() if window.handle == handle),
                None,
            )
            if match is None:
                raise ValueError(
                    "Window handle is not present in the fresh visible window catalog."
                )
            self.automation.activate_window(handle)
            return json.dumps(
                {
                    "action": "Activated visible window.",
                    "executable": match.executable_name,
                    "title": match.title,
                    "window_handle": match.handle,
                },
                ensure_ascii=False,
            )
        if tool.name == "desktop_guide_pointer":
            self.automation.move_cursor(int(arguments["x"]), int(arguments["y"]))
            self.automation.guide_callback(
                int(arguments["x"]), int(arguments["y"]), str(arguments["label"])
            )
            return self._verified_output(
                "Moved the real cursor and displayed guidance without clicking."
            )
        if tool.name == "desktop_move_cursor":
            self.automation.move_cursor(int(arguments["x"]), int(arguments["y"]))
            return self._verified_output("Moved the cursor.")
        if tool.name == "desktop_click":
            self.automation.click(
                str(arguments["button"]),
                int(arguments["count"]),
                int(arguments["x"]) if "x" in arguments else None,
                int(arguments["y"]) if "y" in arguments else None,
            )
            return self._verified_output("Mouse click completed.")
        if tool.name == "desktop_type_text":
            self.automation.type_text(str(arguments["text"]))
            return self._verified_output(
                f"Typed {len(str(arguments['text']))} characters."
            )
        if tool.name == "desktop_press_keys":
            keys = [str(key) for key in arguments["keys"]]
            self.automation.press_keys(keys)
            return self._verified_output(f"Pressed {'+'.join(keys)}.")
        raise ValueError(f"Unsupported desktop tool: {tool.name}")

    @staticmethod
    def _verified_output(action: str) -> str:
        active = get_active_window()
        return json.dumps(
            {
                "action": action,
                "active_application_after": active.executable_name if active else None,
                "active_window_title_after": active.title if active else None,
            },
            ensure_ascii=False,
        )
