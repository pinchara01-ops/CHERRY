"""An in-memory desktop for tests and dry runs."""

from collections.abc import Sequence

from cherry.core.observation import Observation, Rect, UiElement
from cherry.desktop.windows import ActiveWindow


def fake_observation(
    handle: int = 100,
    title: str = "Test window",
    application: str = "test.exe",
    elements: tuple[UiElement, ...] = (),
) -> Observation:
    return Observation(
        window_handle=handle,
        application=application,
        title=title,
        bounds=Rect(100, 50, 900, 650),
        image=f"data:image/png;base64,{title.encode().hex()}",
        image_size=(400, 300),
        elements=elements,
    )


class FakeDesktop:
    """Replays a list of observations; the last one repeats."""

    def __init__(self, observations: Sequence[Observation] | None = None) -> None:
        self.observations = list(observations or [fake_observation()])
        self.foreground = self.observations[0].window_handle
        self.observe_count = 0
        self.actions: list[tuple] = []
        self.escape = False
        self.pointer_moved = False

    def observe(self) -> Observation:
        index = min(self.observe_count, len(self.observations) - 1)
        self.observe_count += 1
        observation = self.observations[index]
        self.foreground = observation.window_handle
        return observation

    def ensure_foreground(self, window_handle: int | None) -> bool:
        return window_handle is not None and window_handle == self.foreground

    def list_windows(self) -> list[ActiveWindow]:
        return [ActiveWindow(100, "Test window", 1, "C:/test.exe")]

    def look_at_window(self, window_handle: int) -> Observation:
        self.actions.append(("look", window_handle))
        return fake_observation(window_handle, "Other window", "other.exe")

    def activate_window(self, window_handle: int) -> None:
        self.actions.append(("activate", window_handle))
        self.foreground = window_handle

    def move_pointer(self, x: int, y: int) -> None:
        self.actions.append(("move", x, y))

    def click(self, x: int, y: int, button: str, count: int) -> None:
        self.actions.append(("click", x, y, button, count))

    def type_text(self, text: str) -> None:
        self.actions.append(("type", text))

    def press_keys(self, keys: Sequence[str]) -> None:
        self.actions.append(("keys", tuple(keys)))

    def settle(self, seconds: float | None = None) -> None:
        del seconds

    def arm_takeover(self) -> None:
        self.pointer_moved = False

    def takeover_reason(self, *, include_pointer: bool) -> str | None:
        if self.escape:
            return "you pressed Esc"
        if include_pointer and self.pointer_moved:
            return "you moved the mouse"
        return None
