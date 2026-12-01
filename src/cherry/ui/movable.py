"""Drag any CHERRY box out of the way, and have it stay where it was put."""

import json
import os
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QAbstractButton, QWidget

DRAG_DISTANCE = 5


class Positions:
    """Remembered places by name; in memory unless given a file."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self._places: dict[str, tuple[int, int]] = {}
        if path and path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                self._places = {str(k): (int(v[0]), int(v[1])) for k, v in data.items()}
            except (OSError, ValueError, TypeError, AttributeError, IndexError):
                self._places = {}

    @classmethod
    def persistent(cls) -> "Positions":
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / ".cherry"
        return cls(base / "CHERRY" / "positions.json")

    def get(self, name: str) -> QPoint | None:
        place = self._places.get(name)
        return QPoint(*place) if place else None

    def put(self, name: str, point: QPoint) -> None:
        self._places[name] = (point.x(), point.y())
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self._places), encoding="utf-8")
        except OSError:
            pass  # Only the position is lost.


def on_screen(point: QPoint, width: int, height: int) -> QPoint:
    """The nearest place that keeps the whole box visible."""

    centre = point + QPoint(width // 2, height // 2)
    screen = QGuiApplication.screenAt(centre) or QGuiApplication.primaryScreen()
    if not screen:
        return point
    area = screen.availableGeometry()
    return QPoint(
        max(area.left(), min(point.x(), area.right() - width + 1)),
        max(area.top(), min(point.y(), area.bottom() - height + 1)),
    )


class Mover(QObject):
    """Makes a frameless box draggable by its background (and any extra handles)."""

    dropped = Signal()

    def __init__(
        self,
        box: QWidget,
        name: str,
        positions: Positions | None = None,
        handles: tuple[QWidget, ...] = (),
    ) -> None:
        super().__init__(box)
        self.box = box
        self.name = name
        self.positions = positions or Positions()
        self._press: QPoint | None = None
        self._dragging = False
        for widget in (box, *handles):
            widget.installEventFilter(self)

    @property
    def chosen(self) -> QPoint | None:
        """Where the user last put the box, if they have moved it."""

        return self.positions.get(self.name)

    def restore(self) -> bool:
        place = self.chosen
        if place is None:
            return False
        self.box.move(on_screen(place, self.box.width(), self.box.height()))
        return True

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        kind = event.type()
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self._press = event.globalPosition().toPoint()
            self._dragging = False
        elif kind == QEvent.Type.MouseMove and self._press is not None:
            here = event.globalPosition().toPoint()
            if self._dragging or (here - self._press).manhattanLength() >= DRAG_DISTANCE:
                self._dragging = True
                self.box.move(self.box.pos() + here - self._press)
                self._press = here
                return True
        elif kind == QEvent.Type.MouseButtonRelease and self._press is not None:
            self._press = None
            if self._dragging:
                self._dragging = False
                self.positions.put(self.name, self.box.pos())
                if isinstance(watched, QAbstractButton):
                    watched.setDown(False)  # Dropping it is not a click.
                self.dropped.emit()
                return True
        return False
