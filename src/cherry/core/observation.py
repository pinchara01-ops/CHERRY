"""What CHERRY sees at one moment. Every model step is grounded in one of these."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Rect:
    """Physical screen pixels."""

    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)

    @property
    def center(self) -> tuple[int, int]:
        return (self.left + self.right) // 2, (self.top + self.bottom) // 2


@dataclass(frozen=True, slots=True)
class UiElement:
    """A control reported by the accessibility tree, valid for one observation only."""

    id: str
    role: str
    name: str
    bounds: Rect


@dataclass(frozen=True, slots=True)
class Observation:
    """The target window, its screenshot and its controls.

    The model only ever speaks in screenshot pixels or element ids. Conversion to
    screen coordinates happens here, so scaling never leaks into prompts or tools.
    """

    window_handle: int | None
    application: str
    title: str
    bounds: Rect
    image: str | None = None
    image_size: tuple[int, int] | None = None
    elements: tuple[UiElement, ...] = ()

    def to_screen(self, x: int, y: int) -> tuple[int, int]:
        width, height = self.image_size or (0, 0)
        if width <= 0 or height <= 0:
            raise ValueError("There is no screenshot, so a pixel position cannot be resolved.")
        if not (0 <= x < width and 0 <= y < height):
            raise ValueError(f"Point ({x}, {y}) is outside the {width}x{height} screenshot.")
        return (
            self.bounds.left + round(x * self.bounds.width / width),
            self.bounds.top + round(y * self.bounds.height / height),
        )

    def element(self, element_id: str) -> UiElement:
        for element in self.elements:
            if element.id == element_id:
                return element
        raise ValueError(f"Element {element_id!r} is not in the current observation.")

    def describe(self) -> str:
        """Text half of the observation, in screenshot coordinates."""

        if self.window_handle is None:
            return "CURRENT SCREEN: no target window is visible."
        lines = [f"CURRENT SCREEN: application {self.application!r}, window {self.title!r}."]
        if self.image and self.image_size:
            width, height = self.image_size
            lines.append(f"The attached screenshot of this window is {width}x{height} pixels.")
        else:
            lines.append("No screenshot is attached. Do not guess pixel coordinates.")
        if self.elements:
            lines.append("Controls (id type name, then centre in screenshot pixels if shown):")
            lines.extend(self._describe_element(element) for element in self.elements)
        return "\n".join(lines)

    def _describe_element(self, element: UiElement) -> str:
        line = f"{element.id} {element.role} {element.name!r}"
        if not self.image_size or not self.bounds.width or not self.bounds.height:
            return line
        x, y = element.bounds.center
        pixel_x = round((x - self.bounds.left) * self.image_size[0] / self.bounds.width)
        pixel_y = round((y - self.bounds.top) * self.image_size[1] / self.bounds.height)
        return f"{line} ({pixel_x}, {pixel_y})"
