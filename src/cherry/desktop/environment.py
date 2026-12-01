"""The only door between the Turn Pipeline and a real desktop."""

from collections.abc import Sequence
from typing import Protocol

from cherry.core.observation import Observation
from cherry.desktop.windows import ActiveWindow


class DesktopEnvironment(Protocol):
    def observe(self) -> Observation:
        """Look at the window the user is working in, right now."""
        ...

    def ensure_foreground(self, window_handle: int | None) -> bool:
        """True if input would reach this window.

        Takes focus back from CHERRY's own windows, never from another application:
        if the user switched away, the caller must re-observe instead of acting.
        """
        ...

    def list_windows(self) -> list[ActiveWindow]: ...

    def activate_window(self, window_handle: int) -> None: ...

    def look_at_window(self, window_handle: int) -> Observation:
        """See a window without bringing it forward."""
        ...

    def move_pointer(self, x: int, y: int) -> None: ...

    def click(self, x: int, y: int, button: str, count: int) -> None: ...

    def type_text(self, text: str) -> None: ...

    def press_keys(self, keys: Sequence[str]) -> None: ...

    def settle(self, seconds: float | None = None) -> None:
        """Give the application time to react before looking again."""
        ...

    def arm_takeover(self) -> None:
        """Remember where the pointer is, so later movement counts as the user's."""
        ...

    def takeover_reason(self, *, include_pointer: bool) -> str | None:
        """Why the user wants control back, or None."""
        ...
