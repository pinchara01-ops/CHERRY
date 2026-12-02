"""A diagram or chart the model asks CHERRY to draw on its whiteboard."""

import json
import re
from dataclasses import dataclass
from enum import StrEnum
from math import isfinite

MAXIMUM_NODES = 14
MAXIMUM_EDGES = 24
MAXIMUM_POINTS = 12
MAXIMUM_SOLIDS = 24
SOLID_SHAPES = ("box", "sphere", "cylinder", "cone", "torus", "plane")
COLOURS = ("#dc3f68", "#3987e5", "#0ca30c", "#fab219", "#9b59d0", "#e8743b")
WORLD_LIMIT = 20.0


class BoardKind(StrEnum):
    FLOW = "flow"
    MINDMAP = "mindmap"
    TIMELINE = "timeline"
    BAR = "bar"
    LINE = "line"
    SCENE = "scene"
    """Shapes in space, drawn in three dimensions, for things best seen from every side."""


CHARTS = {BoardKind.BAR, BoardKind.LINE}


@dataclass(frozen=True, slots=True)
class Node:
    id: str
    label: str
    detail: str = ""


@dataclass(frozen=True, slots=True)
class Edge:
    source: str
    target: str
    label: str = ""


@dataclass(frozen=True, slots=True)
class DataPoint:
    label: str
    value: float


@dataclass(frozen=True, slots=True)
class Solid:
    id: str
    shape: str
    position: tuple[float, float, float] = (0.0, 0.0, 0.0)
    size: tuple[float, float, float] = (1.0, 1.0, 1.0)
    colour: str = COLOURS[0]
    label: str = ""
    detail: str = ""
    spin: bool = False


@dataclass(frozen=True, slots=True)
class Board:
    title: str
    kind: BoardKind
    nodes: tuple[Node, ...] = ()
    edges: tuple[Edge, ...] = ()
    points: tuple[DataPoint, ...] = ()
    unit: str = ""
    solids: tuple[Solid, ...] = ()

    def summary(self) -> str:
        """Enough for the next turn to continue the lesson."""

        items = [node.label for node in self.nodes] or [
            f"{point.label}={point.value:g}" for point in self.points
        ] or [solid.label or solid.shape for solid in self.solids]
        return f"{self.kind.value} '{self.title}' showing {', '.join(items)}"


def _text(value: object, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _nodes(raw: list) -> tuple[Node, ...]:
    nodes: dict[str, Node] = {}
    for item in raw[:MAXIMUM_NODES]:
        identifier = _text(item.get("id"), 40)
        label = _text(item.get("label"), 60)
        if identifier and label:
            nodes.setdefault(identifier, Node(identifier, label, _text(item.get("detail"), 110)))
    return tuple(nodes.values())


def _edges(raw: list, known: set[str]) -> tuple[Edge, ...]:
    edges = []
    for item in raw[:MAXIMUM_EDGES]:
        source, target = _text(item.get("from"), 40), _text(item.get("to"), 40)
        if source in known and target in known and source != target:
            edges.append(Edge(source, target, _text(item.get("label"), 30)))
    return tuple(edges)


def _points(raw: list) -> tuple[DataPoint, ...]:
    points = []
    for item in raw[:MAXIMUM_POINTS]:
        label = _text(item.get("label"), 40)
        value = float(item.get("value"))
        if label and isfinite(value):
            points.append(DataPoint(label, value))
    return tuple(points)


def _vector(raw: object, default: tuple[float, float, float], low: float, high: float):
    try:
        values = [float(item) for item in raw][:3]  # type: ignore[union-attr]
    except (TypeError, ValueError):
        return default
    if len(values) != 3 or not all(isfinite(value) for value in values):
        return default
    return tuple(min(high, max(low, value)) for value in values)


def _solids(raw: list) -> tuple[Solid, ...]:
    solids: dict[str, Solid] = {}
    for number, item in enumerate(raw[:MAXIMUM_SOLIDS]):
        identifier = _text(item.get("id"), 40) or f"s{number}"
        shape = _text(item.get("shape"), 20).casefold()
        if shape not in SOLID_SHAPES:
            continue
        colour = _text(item.get("color") or item.get("colour"), 7)
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", colour):
            colour = COLOURS[number % len(COLOURS)]
        solids.setdefault(
            identifier,
            Solid(
                identifier,
                shape,
                _vector(item.get("position"), (0.0, 0.0, 0.0), -WORLD_LIMIT, WORLD_LIMIT),
                _vector(item.get("size"), (1.0, 1.0, 1.0), 0.05, 10.0),
                colour,
                _text(item.get("label"), 40),
                _text(item.get("detail"), 110),
                item.get("spin") is True,
            ),
        )
    return tuple(solids.values())


def parse_board(source: str) -> Board | None:
    """Read the model's JSON. Anything unusable yields None rather than an error."""

    try:
        data = json.loads(source.strip().removeprefix("```json").strip("`").strip())
        kind = BoardKind(str(data.get("kind", "")).casefold())
        title = _text(data.get("title"), 80) or "Whiteboard"
        if kind is BoardKind.SCENE:
            solids = _solids(data.get("solids") or [])
            if not solids:
                return None
            edges = _edges(data.get("edges") or [], {solid.id for solid in solids})
            return Board(title, kind, edges=edges, solids=solids)
        if kind in CHARTS:
            points = _points(data.get("points") or [])
            if not points:
                return None
            return Board(title, kind, points=points, unit=_text(data.get("unit"), 20))
        nodes = _nodes(data.get("nodes") or [])
        if not nodes:
            return None
        edges = _edges(data.get("edges") or [], {node.id for node in nodes})
        return Board(title, kind, nodes, edges)
    except (ValueError, TypeError, AttributeError):
        return None


def layers(board: Board) -> list[list[Node]]:
    """Rows of a flow diagram: every node sits below the nodes that lead to it."""

    depth = {node.id: 0 for node in board.nodes}
    # Bounded passes, so a cycle cannot push nodes down forever.
    for _ in range(len(board.nodes) - 1):
        changed = False
        for edge in board.edges:
            wanted = depth[edge.source] + 1
            if depth[edge.target] < wanted < len(board.nodes):
                depth[edge.target] = wanted
                changed = True
        if not changed:
            break
    rows: dict[int, list[Node]] = {}
    for node in board.nodes:
        rows.setdefault(depth[node.id], []).append(node)
    return [rows[key] for key in sorted(rows)]


def outline(board: Board) -> list[tuple[Node, int, str | None]]:
    """A mind map as (node, indent level, parent id), roots first, each node once."""

    children: dict[str, list[str]] = {}
    targets = set()
    for edge in board.edges:
        children.setdefault(edge.source, []).append(edge.target)
        targets.add(edge.target)
    by_id = {node.id: node for node in board.nodes}
    seen: set[str] = set()
    result: list[tuple[Node, int, str | None]] = []

    def visit(identifier: str, level: int, parent: str | None) -> None:
        if identifier in seen:
            return
        seen.add(identifier)
        result.append((by_id[identifier], level, parent))
        for child in children.get(identifier, []):
            visit(child, level + 1, identifier)

    for node in board.nodes:
        if node.id not in targets:
            visit(node.id, 0, None)
    for node in board.nodes:  # anything only reachable through a cycle
        visit(node.id, 0, None)
    return result
