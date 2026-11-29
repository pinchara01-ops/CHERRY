"""Something CHERRY draws on screen, already resolved to physical screen pixels."""

from dataclasses import dataclass
from enum import StrEnum

from cherry.core.observation import Rect


class ShapeKind(StrEnum):
    BOX = "box"
    CIRCLE = "circle"
    ARROW = "arrow"


@dataclass(frozen=True, slots=True)
class Shape:
    kind: ShapeKind
    label: str
    bounds: Rect
    start: tuple[int, int] | None = None
    end: tuple[int, int] | None = None
