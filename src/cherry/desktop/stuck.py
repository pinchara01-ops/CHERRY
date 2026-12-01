"""Notice that the user may be stuck, without looking at or sending anything.

Only the front window, how long it has been there and how long the keyboard and
mouse have been quiet are used.
"""

import ctypes
from ctypes import wintypes

SAME_WINDOW_SECONDS = 90
QUIET_FROM_SECONDS = 45
# Quiet for longer than this means they walked away.
QUIET_UNTIL_SECONDS = 240
COOLDOWN_SECONDS = 15 * 60
DECLINED_SECONDS = 30 * 60

# Sitting still in these is normal.
PASSIVE_APPLICATIONS = {
    "vlc.exe",
    "potplayermini64.exe",
    "wmplayer.exe",
    "microsoft.media.player.exe",
    "zoom.exe",
    "ms-teams.exe",
    "spotify.exe",
    "powerpnt.exe",
    "lockapp.exe",
}


class _LastInput(ctypes.Structure):
    _fields_ = [("size", wintypes.UINT), ("tick", wintypes.DWORD)]


def idle_seconds() -> float:
    if not hasattr(ctypes, "windll"):
        return 0.0
    information = _LastInput(ctypes.sizeof(_LastInput), 0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(information)):
        return 0.0
    elapsed = (ctypes.windll.kernel32.GetTickCount() - information.tick) & 0xFFFFFFFF
    return elapsed / 1000


def is_full_screen(left: int, top: int, right: int, bottom: int) -> bool:
    if not hasattr(ctypes, "windll"):
        return False
    width = ctypes.windll.user32.GetSystemMetrics(0)
    height = ctypes.windll.user32.GetSystemMetrics(1)
    return left <= 0 and top <= 0 and right >= width and bottom >= height


class StuckDetector:
    def __init__(self) -> None:
        self._window: int | None = None
        self._since = 0.0
        self._quiet_until = 0.0

    def update(
        self,
        window: int | None,
        application: str,
        idle: float,
        full_screen: bool,
        now: float,
    ) -> bool:
        """True once when an offer of help is appropriate."""

        if window != self._window:
            self._window, self._since = window, now
            return False
        if (
            window is None
            or full_screen
            or application.casefold() in PASSIVE_APPLICATIONS
            or now < self._quiet_until
            or now - self._since < SAME_WINDOW_SECONDS
            or not QUIET_FROM_SECONDS <= idle <= QUIET_UNTIL_SECONDS
        ):
            return False
        self._quiet_until = now + COOLDOWN_SECONDS
        return True

    def declined(self, now: float) -> None:
        self._quiet_until = now + DECLINED_SECONDS
