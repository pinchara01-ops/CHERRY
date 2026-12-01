"""Notice deep focus from how busy the keyboard and mouse are.

No keys are read: only how long input has been quiet, whether the pointer moved
and which window is in front.
"""

from collections import deque
from enum import StrEnum

SAMPLES = 90
"""One sample a second: this much steady work counts as focus."""
ACTIVE_IDLE_SECONDS = 5
PAUSE_SECONDS = 15
ACTIVE_SHARE = 0.8
TYPING_SHARE = 0.5


class FlowChange(StrEnum):
    ENTERED = "entered"
    LEFT = "left"


class FlowDetector:
    def __init__(self, samples: int = SAMPLES) -> None:
        self.samples = samples
        self.focused = False
        self._history: deque[tuple[bool, bool]] = deque(maxlen=samples)
        self._window: int | None = None
        self._pointer: tuple[int, int] | None = None

    def reset(self) -> None:
        self.focused = False
        self._history.clear()

    def update(
        self, window: int | None, idle: float, pointer: tuple[int, int]
    ) -> FlowChange | None:
        still = pointer == self._pointer
        self._pointer = pointer
        if self.focused:
            if idle >= PAUSE_SECONDS:
                self.reset()
                return FlowChange.LEFT
            return None
        if window != self._window or idle >= PAUSE_SECONDS:
            self._window = window
            self._history.clear()
            return None
        active = idle < ACTIVE_IDLE_SECONDS
        # Input while the pointer rests is almost always typing.
        self._history.append((active, active and still))
        if len(self._history) < self.samples:
            return None
        busy = sum(active for active, _typing in self._history)
        typing = sum(typing for _active, typing in self._history)
        if busy < self.samples * ACTIVE_SHARE or typing < self.samples * TYPING_SHARE:
            return None
        self.focused = True
        return FlowChange.ENTERED
