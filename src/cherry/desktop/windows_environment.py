"""DesktopEnvironment backed by the real Windows desktop."""

import ctypes
import os
import time
from collections.abc import Callable, Sequence
from ctypes import wintypes
from math import dist

from cherry.core.observation import Observation, Rect
from cherry.desktop.automation import WindowsAutomation
from cherry.desktop.capture import (
    encode_for_model,
    grab_screen_region,
    hidden_from_own_capture,
)
from cherry.desktop.uia import read_elements
from cherry.desktop.window_capture import grab_window
from cherry.desktop.windows import ActiveWindow, get_active_window, list_visible_windows

DWMWA_EXTENDED_FRAME_BOUNDS = 9
VIRTUAL_SCREEN_METRICS = (76, 77, 78, 79)
GLIDE_STEPS = 24
GLIDE_SECONDS = 0.35


def window_bounds(window: ActiveWindow) -> Rect:
    """Visible frame of a window, without invisible borders, clipped to the screens."""

    frame = wintypes.RECT()
    dwmapi = ctypes.WinDLL("dwmapi")
    dwmapi.DwmGetWindowAttribute.argtypes = [
        wintypes.HWND,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    failed = dwmapi.DwmGetWindowAttribute(
        window.handle,
        DWMWA_EXTENDED_FRAME_BOUNDS,
        ctypes.byref(frame),
        ctypes.sizeof(frame),
    )
    if failed:
        frame = wintypes.RECT(window.left, window.top, window.right, window.bottom)
    metrics = ctypes.windll.user32.GetSystemMetrics
    left, top, width, height = (metrics(index) for index in VIRTUAL_SCREEN_METRICS)
    return Rect(
        max(frame.left, left),
        max(frame.top, top),
        min(frame.right, left + width),
        min(frame.bottom, top + height),
    )


def process_at(x: int, y: int) -> int:
    """Process that would receive a click here. Click-through overlays are skipped."""

    user32 = ctypes.WinDLL("user32")
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = wintypes.HWND
    process_id = wintypes.DWORD()
    handle = user32.WindowFromPoint(wintypes.POINT(x, y))
    if handle:
        user32.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(process_id))
    return process_id.value


class QuietApps:
    """Remembers applications that report no controls, so they are not asked again.

    Reading the accessibility tree of an app that draws its own interface (DaVinci
    Resolve, games) can take seconds and finds nothing; the screenshot is enough.
    """

    EMPTY_TIMES = 2
    FORGET_AFTER = 600.0

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self._empty: dict[str, tuple[int, float]] = {}

    def skip(self, application: str) -> bool:
        count, last = self._empty.get(application.casefold(), (0, 0.0))
        if count >= self.EMPTY_TIMES and self.clock() - last < self.FORGET_AFTER:
            return True
        return False

    def record(self, application: str, found: int) -> None:
        key = application.casefold()
        if found:
            self._empty.pop(key, None)
            return
        count, _last = self._empty.get(key, (0, 0.0))
        self._empty[key] = (count + 1, self.clock())


class WindowsDesktop:
    def __init__(
        self,
        automation: WindowsAutomation | None = None,
        include_screenshot: Callable[[], bool] = lambda: True,
        settle_seconds: float = 0.8,
        takeover_distance: int = 40,
    ) -> None:
        self.automation = automation or WindowsAutomation()
        self.include_screenshot = include_screenshot
        self.settle_seconds = settle_seconds
        self.takeover_distance = takeover_distance
        self.last_external: ActiveWindow | None = None
        self.quiet = QuietApps()
        self._armed_position: tuple[int, int] | None = None

    def track_foreground(self) -> ActiveWindow | None:
        """Remember the last window that was not CHERRY. Call periodically."""

        active = get_active_window()
        if active and active.process_id != os.getpid():
            self.last_external = active
        return self.last_external

    def observe(self) -> Observation:
        target = self.track_foreground()
        if not target or not self.ensure_foreground(target.handle):
            return Observation(None, "Unknown", "", Rect(0, 0, 0, 0))
        bounds = window_bounds(target)
        # Read controls first: the screenshot should be the newest thing the model sees.
        if self.quiet.skip(target.executable_name):
            elements = ()
        else:
            elements = read_elements(target.handle, bounds)
            self.quiet.record(target.executable_name, len(elements))
        image = image_size = None
        if self.include_screenshot():
            with hidden_from_own_capture():
                grabbed = grab_screen_region(bounds)
            encoded = encode_for_model(grabbed)
            if encoded:
                image, image_size = encoded
        return Observation(
            window_handle=target.handle,
            application=target.executable_name,
            title=target.title,
            bounds=bounds,
            image=image,
            image_size=image_size,
            elements=elements,
        )

    def look_at_window(self, window_handle: int) -> Observation:
        window = next(
            (item for item in self.list_windows() if item.handle == window_handle), None
        )
        if not window:
            raise ValueError("That window handle is not in the current window list.")
        bounds = window_bounds(window)
        elements = read_elements(window_handle, bounds, limit=80)
        image = image_size = None
        if self.include_screenshot():
            encoded = encode_for_model(grab_window(window_handle))
            if encoded:
                image, image_size = encoded
        if not image:
            active = get_active_window()
            if active and active.handle == window_handle:
                with hidden_from_own_capture():
                    grabbed = grab_screen_region(bounds)
                encoded = encode_for_model(grabbed)
                if encoded:
                    image, image_size = encoded
        if not image and not elements:
            raise RuntimeError(
                "CHERRY could not see that window. Windows that draw with the graphics card, "
                "such as DaVinci Resolve, cannot be read from behind other windows, and a "
                "minimised window cannot be read at all. Ask the user to bring it to the front."
            )
        return Observation(
            window_handle, window.executable_name, window.title, bounds, image, image_size,
            elements,
        )

    def ensure_foreground(self, window_handle: int | None) -> bool:
        if not window_handle:
            return False
        active = get_active_window()
        if active and active.handle == window_handle:
            return True
        if active and active.process_id != os.getpid():
            return False
        try:
            self.automation.activate_window(window_handle)
        except RuntimeError:
            return False
        time.sleep(0.15)
        return True

    def list_windows(self) -> list[ActiveWindow]:
        return [window for window in list_visible_windows() if window.process_id != os.getpid()]

    def activate_window(self, window_handle: int) -> None:
        self.automation.activate_window(window_handle)
        time.sleep(0.15)
        self.track_foreground()

    def move_pointer(self, x: int, y: int) -> None:
        """Glide there, so someone watching can follow where CHERRY is going."""

        start_x, start_y = self.automation.cursor_position()
        for step in range(1, GLIDE_STEPS):
            share = step / GLIDE_STEPS
            eased = share * share * (3 - 2 * share)
            self.automation.move_cursor(
                round(start_x + (x - start_x) * eased),
                round(start_y + (y - start_y) * eased),
            )
            time.sleep(GLIDE_SECONDS / GLIDE_STEPS)
        self.automation.move_cursor(x, y)

    def click(self, x: int, y: int, button: str, count: int) -> None:
        if process_at(x, y) == os.getpid():
            raise RuntimeError(
                "Nothing was clicked: one of CHERRY's own windows covers that spot."
            )
        self.move_pointer(x, y)
        self.automation.click(button, count, x, y)

    def type_text(self, text: str) -> None:
        self.automation.type_text(text)

    def press_keys(self, keys: Sequence[str]) -> None:
        self.automation.press_keys(keys)

    def settle(self, seconds: float | None = None) -> None:
        time.sleep(self.settle_seconds if seconds is None else seconds)

    def arm_takeover(self) -> None:
        self.automation.escape_pressed()
        self._armed_position = self.automation.cursor_position()

    def takeover_reason(self, *, include_pointer: bool) -> str | None:
        if self.automation.escape_pressed():
            return "you pressed Esc"
        if (
            include_pointer
            and self._armed_position
            and dist(self._armed_position, self.automation.cursor_position())
            > self.takeover_distance
        ):
            return "you moved the mouse"
        return None
