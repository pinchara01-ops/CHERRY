"""Load a character's frames from a folder: idle_01.png, speaking_02.png and so on."""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtGui import QImageReader, QPixmap

STATES = (
    "idle",
    "listening",
    "thinking",
    "speaking",
    "pointing",
    "offering",
    "happy",
    "error",
)
_FRAME = re.compile(rf"^({'|'.join(STATES)})(?:[_-](\d+))?\.png$", re.IGNORECASE)
MAXIMUM_FRAMES = 60
MAXIMUM_EDGE = 2048
DEFAULT_FRAMES_PER_SECOND = 8


@dataclass
class Character:
    frames: dict[str, list[QPixmap]] = field(default_factory=dict)
    frames_per_second: int = DEFAULT_FRAMES_PER_SECOND

    def frame(self, state: str, tick: int) -> QPixmap | None:
        """The picture for this moment; states without art borrow the idle ones."""

        pictures = self.frames.get(state) or self.frames.get("idle")
        return pictures[tick % len(pictures)] if pictures else None


def load_character(folder: Path) -> Character:
    character = Character()
    if not folder.is_dir():
        return character
    found: dict[str, list[tuple[int, Path]]] = {}
    for path in folder.iterdir():
        match = _FRAME.match(path.name)
        if match and path.is_file():
            found.setdefault(match[1].lower(), []).append((int(match[2] or 0), path))
    for state, items in found.items():
        pictures = []
        for _number, path in sorted(items)[:MAXIMUM_FRAMES]:
            size = QImageReader(str(path)).size()
            if size.width() > MAXIMUM_EDGE or size.height() > MAXIMUM_EDGE:
                continue
            picture = QPixmap(str(path))
            if not picture.isNull():
                pictures.append(picture)
        if pictures:
            character.frames[state] = pictures
    settings = folder / "character.json"
    if settings.is_file():
        try:
            rate = int(json.loads(settings.read_text(encoding="utf-8"))["frames_per_second"])
            character.frames_per_second = min(30, max(1, rate))
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return character
