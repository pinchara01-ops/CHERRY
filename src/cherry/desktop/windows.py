import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


@dataclass(frozen=True, slots=True)
class ActiveWindow:
    handle: int
    title: str
    process_id: int
    executable_path: str | None
    left: int = 0
    top: int = 0
    right: int = 0
    bottom: int = 0

    @property
    def executable_name(self) -> str:
        if not self.executable_path:
            return "Unknown"
        return Path(self.executable_path).name


def _window_title(user32: ctypes.WinDLL, handle: int) -> str:
    length = user32.GetWindowTextLengthW(handle)
    if length <= 0:
        return ""
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(handle, buffer, len(buffer))
    return buffer.value


def _process_path(kernel32: ctypes.WinDLL, process_id: int) -> str | None:
    process_handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, process_id)
    if not process_handle:
        return None
    try:
        size = wintypes.DWORD(32768)
        buffer = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(process_handle, 0, buffer, ctypes.byref(size)):
            return buffer.value
        return None
    finally:
        kernel32.CloseHandle(process_handle)


def get_active_window() -> ActiveWindow | None:
    if not hasattr(ctypes, "windll"):
        return None

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    handle = user32.GetForegroundWindow()
    if not handle:
        return None

    process_id = wintypes.DWORD()
    user32.GetWindowThreadProcessId(handle, ctypes.byref(process_id))
    rectangle = wintypes.RECT()
    user32.GetWindowRect(handle, ctypes.byref(rectangle))
    return ActiveWindow(
        handle=int(handle),
        title=_window_title(user32, handle),
        process_id=int(process_id.value),
        executable_path=_process_path(kernel32, process_id.value),
        left=rectangle.left,
        top=rectangle.top,
        right=rectangle.right,
        bottom=rectangle.bottom,
    )

