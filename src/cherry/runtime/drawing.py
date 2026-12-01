"""Turn the model's drawing requests into screen shapes, grounded in one observation."""

from collections.abc import Sequence

from cherry.core.observation import Observation, Rect
from cherry.core.shapes import Shape, ShapeKind
from cherry.runtime.reply import DrawRequest

MAXIMUM_SHAPES = 6


def _pixel(observation: Observation, x: int, y: int) -> tuple[int, int]:
    """Screenshot pixels to screen, pulling edge values just inside the image."""

    if not observation.image_size:
        raise ValueError("There is no screenshot to draw against.")
    width, height = observation.image_size
    return observation.to_screen(min(max(x, 0), width - 1), min(max(y, 0), height - 1))


def _region(observation: Observation, target: str | tuple[int, ...]) -> Rect:
    if isinstance(target, str):
        return observation.element(target).bounds
    if len(target) == 4:
        x, y, width, height = target
        left, top = _pixel(observation, x, y)
        right, bottom = _pixel(observation, x + width, y + height)
        return Rect(left, top, right, bottom)
    if len(target) == 3:
        x, y, radius = target
        left, top = _pixel(observation, x - radius, y - radius)
        right, bottom = _pixel(observation, x + radius, y + radius)
        return Rect(left, top, right, bottom)
    x, y = _pixel(observation, *target)
    return Rect(x, y, x, y)


def _shape(observation: Observation, request: DrawRequest) -> Shape:
    if request.kind is ShapeKind.ARROW:
        start = _region(observation, request.targets[0]).center
        end = _region(observation, request.targets[1]).center
        bounds = Rect(
            min(start[0], end[0]),
            min(start[1], end[1]),
            max(start[0], end[0]),
            max(start[1], end[1]),
        )
        return Shape(request.kind, request.label, bounds, start, end)
    bounds = _region(observation, request.targets[0])
    if bounds.width < 2 or bounds.height < 2:
        raise ValueError("The area to highlight is empty.")
    return Shape(request.kind, request.label, bounds)


def resolve_shapes(
    observation: Observation, requests: Sequence[DrawRequest]
) -> tuple[tuple[Shape, ...], int]:
    """Return the drawable shapes and how many requests could not be placed."""

    shapes: list[Shape] = []
    failed = 0
    for request in requests[:MAXIMUM_SHAPES]:
        try:
            shapes.append(_shape(observation, request))
        except ValueError:
            failed += 1
    return tuple(shapes), failed


TARGET_RADIUS = 22
"""Screen pixels around a pointed-at spot that has no listed control."""


def highlight(
    observation: Observation, element_id: str | None, point: tuple[int, int]
) -> Shape:
    """The mark that shows which thing is meant, when the model drew nothing itself."""

    if element_id:
        try:
            bounds = observation.element(element_id).bounds
        except ValueError:
            bounds = None
        if bounds and bounds.width >= 2 and bounds.height >= 2:
            return Shape(ShapeKind.BOX, "", bounds)
    x, y = point
    around = Rect(
        x - TARGET_RADIUS, y - TARGET_RADIUS, x + TARGET_RADIUS, y + TARGET_RADIUS
    )
    return Shape(ShapeKind.CIRCLE, "", around)
