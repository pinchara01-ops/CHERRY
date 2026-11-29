"""The small tag protocol the model uses to point and to update the task."""

import re
from dataclasses import dataclass

_TAG = re.compile(r"\[(POINT|TASK|GOAL):([^\[\]]*)\]", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class PointRequest:
    label: str
    element_id: str | None = None
    x: int | None = None
    y: int | None = None


@dataclass(frozen=True, slots=True)
class Reply:
    text: str
    point: PointRequest | None = None
    task_done: bool = False
    goal: str | None = None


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
    for match in _TAG.finditer(text):
        kind, body = match[1].upper(), match[2]
        if kind == "POINT":
            point = _parse_point(body) or point
        elif kind == "TASK":
            task_done = body.strip().casefold() == "done"
        else:
            goal = body.strip() or goal
    cleaned = re.sub(r"[ \t]+(?=\n|$)", "", _TAG.sub("", text)).strip()
    return Reply(cleaned, point, task_done, goal)
