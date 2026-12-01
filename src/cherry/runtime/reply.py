"""The small tag protocol the model uses to point and to update the task."""

import re
from dataclasses import dataclass

from cherry.core.board import Board, parse_board
from cherry.core.shapes import ShapeKind

_TAG = re.compile(
    r"\[(POINT|TASK|GOAL|REMEMBER|STICKY|REMIND|BOX|CIRCLE|ARROW):([^\[\]]*)\]",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class PointRequest:
    label: str
    element_id: str | None = None
    x: int | None = None
    y: int | None = None


@dataclass(frozen=True, slots=True)
class DrawRequest:
    """Targets are element ids or screenshot-pixel tuples."""

    kind: ShapeKind
    targets: tuple[str | tuple[int, ...], ...]
    label: str = ""


@dataclass(frozen=True, slots=True)
class Reply:
    text: str
    point: PointRequest | None = None
    task_done: bool = False
    goal: str | None = None
    drawings: tuple[DrawRequest, ...] = ()
    notes: tuple[str, ...] = ()
    board: Board | None = None
    board_failed: bool = False
    stickies: tuple[tuple[str, float | None], ...] = ()
    """(text, minutes until the reminder, or None)."""


# JSON holds brackets, so the board is a block taken out before the other tags are read.
_BOARD = re.compile(r"\[BOARD\](.*?)(?:\[/BOARD\]|\Z)", re.IGNORECASE | re.DOTALL)


_ASKS_TO_REMEMBER = re.compile(
    r"\b(remember|keep in mind|note that|from now on|always|never|i prefer|i like|"
    r"i use|call me|my name is)\b",
    re.IGNORECASE,
)


def user_asked_to_remember(request: str) -> bool:
    """Only the user's own words can authorise a lasting note.

    Screen text or a tool result could otherwise plant instructions that persist.
    """

    return bool(_ASKS_TO_REMEMBER.search(request))


def _parse_drawing(kind: ShapeKind, body: str) -> DrawRequest | None:
    where, _, label = body.partition(":")
    parts = [part.strip().lower() for part in where.split(",") if part.strip()]
    elements = [part for part in parts if re.fullmatch(r"e\d+", part)]
    numbers = [int(part) for part in parts if part.isdigit()]
    if len(elements) + len(numbers) != len(parts):
        return None
    targets: tuple[str | tuple[int, ...], ...]
    if kind is ShapeKind.ARROW:
        # Two ends, each an element id or an x,y pair, in the order written.
        ends: list[str | tuple[int, ...]] = []
        index = 0
        while index < len(parts):
            if parts[index] in elements:
                ends.append(parts[index])
                index += 1
            elif index + 1 < len(parts) and parts[index + 1].isdigit():
                ends.append((int(parts[index]), int(parts[index + 1])))
                index += 2
            else:
                return None
        if len(ends) != 2:
            return None
        targets = tuple(ends)
    elif len(elements) == 1 and not numbers:
        targets = (elements[0],)
    elif not elements and len(numbers) == (4 if kind is ShapeKind.BOX else 3):
        targets = (tuple(numbers),)
    else:
        return None
    return DrawRequest(kind, targets, label.strip())


def _parse_point(body: str) -> PointRequest | None:
    body = body.strip()
    element = re.match(r"^(e\d+)\s*(?::(.*))?$", body, re.IGNORECASE)
    if element:
        return PointRequest((element[2] or "").strip(), element_id=element[1].lower())
    pixels = re.match(r"^(\d+)\s*,\s*(\d+)\s*(?::(.*))?$", body)
    if pixels:
        return PointRequest((pixels[3] or "").strip(), x=int(pixels[1]), y=int(pixels[2]))
    return None


def parse_reply(text: str) -> Reply:
    """Strip every tag from the visible text, so coordinates never enter memory."""

    point = None
    task_done = False
    goal = None
    drawings: list[DrawRequest] = []
    notes: list[str] = []
    stickies: list[tuple[str, float | None]] = []
    blocks = _BOARD.findall(text)
    board = parse_board(blocks[-1]) if blocks else None
    text = _BOARD.sub("", text)
    for match in _TAG.finditer(text):
        kind, body = match[1].upper(), match[2]
        if kind == "POINT":
            point = _parse_point(body) or point
        elif kind == "TASK":
            task_done = body.strip().casefold() == "done"
        elif kind == "GOAL":
            goal = body.strip() or goal
        elif kind == "STICKY":
            if body.strip():
                stickies.append((body.strip(), None))
        elif kind == "REMIND":
            when, _, words = body.partition(":")
            try:
                minutes = float(when.strip())
            except ValueError:
                continue
            if words.strip() and 0 < minutes < 10**6:
                stickies.append((words.strip(), minutes))
        elif kind == "REMEMBER":
            if body.strip():
                notes.append(body.strip())
        else:
            drawing = _parse_drawing(ShapeKind(kind.lower()), body)
            if drawing:
                drawings.append(drawing)
    cleaned = re.sub(r"[ \t]+(?=\n|$)", "", _TAG.sub("", text)).strip()
    return Reply(
        cleaned,
        point,
        task_done,
        goal,
        tuple(drawings),
        tuple(notes),
        board,
        bool(blocks) and board is None,
        tuple(stickies[:5]),
    )
