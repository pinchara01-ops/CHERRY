"""Hold a shortcut to talk, release to send, without a keyboard hook."""

import ctypes
import time
from collections.abc import Callable
from enum import StrEnum

MINIMUM_HOLD = 0.4

LEFT_CTRL, RIGHT_CTRL = 0xA2, 0xA3
CTRL, SHIFT, ALT = 0x11, 0x10, 0x12
LEFT_WIN = 0x5B
ESCAPE = 0x1B


class Shortcut(StrEnum):
    BOTH_CTRL = "both_ctrl"
    CTRL_WIN = "ctrl_win"
    CTRL_ALT = "ctrl_alt"


KEYS = {
    Shortcut.BOTH_CTRL: (LEFT_CTRL, RIGHT_CTRL),
    Shortcut.CTRL_WIN: (CTRL, LEFT_WIN),
    Shortcut.CTRL_ALT: (CTRL, ALT),
}
LABELS = {
    Shortcut.BOTH_CTRL: "Both Ctrl keys",
    Shortcut.CTRL_WIN: "Ctrl + Windows (Wispr Flow uses this too)",
    Shortcut.CTRL_ALT: "Ctrl + Alt",
}
# Codes that are merely other names for a key in the shortcut.
ALIASES = {
    LEFT_CTRL: {CTRL},
    RIGHT_CTRL: {CTRL},
    CTRL: {LEFT_CTRL, RIGHT_CTRL},
    ALT: {0xA4, 0xA5},
    LEFT_WIN: set(),
}


class TalkEvent(StrEnum):
    START = "start"
    SEND = "send"
    CANCEL = "cancel"


def windows_key_down(code: int) -> bool:
    if not hasattr(ctypes, "windll"):
        return False
    return bool(ctypes.windll.user32.GetAsyncKeyState(code) & 0x8000)


class HoldToTalk:
    """Start on the full shortcut, send on release, cancel if it turns out to be typing."""

    def __init__(
        self,
        shortcut: Shortcut = Shortcut.BOTH_CTRL,
        key_down: Callable[[int], bool] = windows_key_down,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.shortcut = shortcut
        self.key_down = key_down
        self.clock = clock
        self._started: float | None = None
        self._wait_for_release = False

    @property
    def holding(self) -> bool:
        return self._started is not None

    def _another_key_down(self) -> bool:
        keys = KEYS[self.shortcut]
        ignored = set(keys).union(*(ALIASES[key] for key in keys))
        # Mouse buttons sit below 8. Esc is left alone: others watch for its presses.
        return any(
            self.key_down(code)
            for code in range(0x08, 0xFF)
            if code not in ignored and code != ESCAPE
        )

    def poll(self) -> TalkEvent | None:
        down = [self.key_down(key) for key in KEYS[self.shortcut]]
        if self._wait_for_release:
            self._wait_for_release = any(down)
            return None
        if self._started is None:
            if all(down) and not self._another_key_down():
                self._started = self.clock()
                return TalkEvent.START
            return None
        if all(down):
            # For example Ctrl+Alt+Space, which opens the palette instead.
            if self._another_key_down():
                self._started = None
                self._wait_for_release = True
                return TalkEvent.CANCEL
            return None
        held = self.clock() - self._started
        self._started = None
        self._wait_for_release = any(down)
        return TalkEvent.SEND if held >= MINIMUM_HOLD else TalkEvent.CANCEL
