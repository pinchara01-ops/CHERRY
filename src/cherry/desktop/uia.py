"""Read control names and exact bounds from Windows UI Automation.

Uses the COM vtables directly through ctypes, so CHERRY needs no extra package.
Applications that draw their own UI (DaVinci Resolve, games) report little or
nothing here; the screenshot is the fallback for those.
"""

import ctypes
import time
from ctypes import wintypes

from cherry.core.observation import Rect, UiElement

CLSID_CUIAUTOMATION = "{ff48dba4-60ef-4201-aa87-54103eef594e}"
IID_IUIAUTOMATION = "{30cbe57d-d9d0-452a-ab13-7ac5ac4825ee}"
TREE_SCOPE_DESCENDANTS = 4
CLSCTX_INPROC_SERVER = 1

# IUnknown / IUIAutomation* vtable slots.
RELEASE = 2
AUTOMATION_ELEMENT_FROM_HANDLE = 6
AUTOMATION_CREATE_TRUE_CONDITION = 21
ELEMENT_FIND_ALL = 6
ELEMENT_CONTROL_TYPE = 21
ELEMENT_NAME = 23
ELEMENT_IS_ENABLED = 28
ELEMENT_IS_OFFSCREEN = 38
ELEMENT_BOUNDS = 43
ARRAY_LENGTH = 3
ARRAY_GET = 4

INTERACTIVE_ROLES = {
    50000: "Button",
    50002: "CheckBox",
    50003: "ComboBox",
    50004: "Edit",
    50005: "Link",
    50007: "ListItem",
    50011: "MenuItem",
    50013: "RadioButton",
    50015: "Slider",
    50016: "Spinner",
    50019: "Tab",
    50024: "TreeItem",
    50029: "DataItem",
    50031: "SplitButton",
    50035: "Header",
}


class Guid(ctypes.Structure):
    _fields_ = [
        ("data1", wintypes.DWORD),
        ("data2", wintypes.WORD),
        ("data3", wintypes.WORD),
        ("data4", ctypes.c_ubyte * 8),
    ]


def _guid(text: str) -> Guid:
    value = Guid()
    ctypes.oledll.ole32.CLSIDFromString(text, ctypes.byref(value))
    return value


def _method(pointer: ctypes.c_void_p, slot: int, prototype):
    table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return prototype(table[slot])


def _call(pointer: ctypes.c_void_p, slot: int, argument_types: tuple, *arguments) -> None:
    prototype = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *argument_types)
    _method(pointer, slot, prototype)(pointer, *arguments)


def _release(pointer: ctypes.c_void_p) -> None:
    if pointer:
        prototype = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)
        _method(pointer, RELEASE, prototype)(pointer)


def _object(
    pointer: ctypes.c_void_p, slot: int, argument_types: tuple = (), arguments: tuple = ()
) -> ctypes.c_void_p:
    result = ctypes.c_void_p()
    _call(
        pointer,
        slot,
        (*argument_types, ctypes.POINTER(ctypes.c_void_p)),
        *arguments,
        ctypes.byref(result),
    )
    return result


def _integer(pointer: ctypes.c_void_p, slot: int) -> int:
    result = ctypes.c_int()
    _call(pointer, slot, (ctypes.POINTER(ctypes.c_int),), ctypes.byref(result))
    return result.value


def _name(element: ctypes.c_void_p) -> str:
    text = _object(element, ELEMENT_NAME)
    if not text:
        return ""
    try:
        return ctypes.wstring_at(text)
    finally:
        free = ctypes.windll.oleaut32.SysFreeString
        free.argtypes = [ctypes.c_void_p]
        free(text)


def _visible_bounds(element: ctypes.c_void_p, window: Rect) -> Rect | None:
    raw = wintypes.RECT()
    _call(element, ELEMENT_BOUNDS, (ctypes.POINTER(wintypes.RECT),), ctypes.byref(raw))
    bounds = Rect(raw.left, raw.top, raw.right, raw.bottom)
    if bounds.width < 3 or bounds.height < 3:
        return None
    x, y = bounds.center
    if not (window.left <= x < window.right and window.top <= y < window.bottom):
        return None
    return bounds


def _describe(element: ctypes.c_void_p, window: Rect) -> tuple[str, str, Rect] | None:
    role = INTERACTIVE_ROLES.get(_integer(element, ELEMENT_CONTROL_TYPE))
    if not role or _integer(element, ELEMENT_IS_OFFSCREEN):
        return None
    if not _integer(element, ELEMENT_IS_ENABLED):
        return None
    bounds = _visible_bounds(element, window)
    if not bounds:
        return None
    name = " ".join(_name(element).split())[:80]
    if not name and role not in {"Edit", "ComboBox"}:
        return None
    return role, name, bounds


def read_elements(
    window_handle: int,
    window: Rect,
    limit: int = 150,
    time_budget: float = 2.5,
) -> tuple[UiElement, ...]:
    """Best effort: an unreadable tree yields no elements rather than an error."""

    if not hasattr(ctypes, "oledll"):
        return ()
    ole32 = ctypes.windll.ole32
    initialized = ole32.CoInitializeEx(None, 0) in (0, 1)
    held: list[ctypes.c_void_p] = []
    elements: list[UiElement] = []
    try:
        automation = ctypes.c_void_p()
        ctypes.oledll.ole32.CoCreateInstance(
            ctypes.byref(_guid(CLSID_CUIAUTOMATION)),
            None,
            CLSCTX_INPROC_SERVER,
            ctypes.byref(_guid(IID_IUIAUTOMATION)),
            ctypes.byref(automation),
        )
        held.append(automation)
        root = _object(
            automation,
            AUTOMATION_ELEMENT_FROM_HANDLE,
            (wintypes.HWND,),
            (window_handle,),
        )
        held.append(root)
        condition = _object(automation, AUTOMATION_CREATE_TRUE_CONDITION)
        held.append(condition)
        found = _object(
            root,
            ELEMENT_FIND_ALL,
            (ctypes.c_int, ctypes.c_void_p),
            (TREE_SCOPE_DESCENDANTS, condition),
        )
        held.append(found)
        deadline = time.monotonic() + time_budget
        for index in range(_integer(found, ARRAY_LENGTH)):
            if len(elements) >= limit or time.monotonic() > deadline:
                break
            element = _object(found, ARRAY_GET, (ctypes.c_int,), (index,))
            try:
                described = _describe(element, window)
                if described:
                    elements.append(UiElement(f"e{len(elements) + 1}", *described))
            except OSError:
                continue
            finally:
                _release(element)
    except (OSError, ValueError):
        return tuple(elements)
    finally:
        for pointer in reversed(held):
            _release(pointer)
        if initialized:
            ole32.CoUninitialize()
    return tuple(elements)
