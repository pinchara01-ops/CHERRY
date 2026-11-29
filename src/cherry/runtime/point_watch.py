"""Follow one pointed-at control until the user clicks it."""

from enum import StrEnum
from math import dist

from cherry.runtime.pipeline import ScreenPoint


class PointState(StrEnum):
    VISIBLE = "visible"
    HIDDEN = "hidden"
    CLICKED = "clicked"


class PointWatcher:
    """The hint hides while another window is in front and returns with its window."""

    def __init__(self, point: ScreenPoint, button_down: bool, tolerance: int = 48) -> None:
        self.point = point
        self.tolerance = tolerance
        self._button_was_down = button_down

    def update(
        self,
        foreground_handle: int | None,
        button_down: bool,
        cursor: tuple[int, int],
    ) -> PointState:
        pressed = button_down and not self._button_was_down
        self._button_was_down = button_down
        if foreground_handle != self.point.window_handle:
            return PointState.HIDDEN
        if pressed and dist(cursor, (self.point.x, self.point.y)) <= self.tolerance:
            return PointState.CLICKED
        return PointState.VISIBLE
