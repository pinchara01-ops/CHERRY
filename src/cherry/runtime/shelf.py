"""The gravity shelf: things set aside to be combined later. Saved on this computer."""

import json
import os
import re
import uuid
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path

from cherry.runtime.attachments import Attachment

MAXIMUM_ITEMS = 20
MAXIMUM_TEXT = 8000
MAXIMUM_IMAGE = 2_000_000
"""Characters of one image's data URL."""
SWEPT_IMAGES = 4

_LINK = re.compile(r"^https?://\S+$", re.IGNORECASE)

SWEEP_REQUEST = (
    "Sweep my gravity shelf: combine the shelf items into a short report of what they say "
    "together, point out anything that disagrees, and draw how they relate on the whiteboard. "
    "Use only the shelf items, not whatever is on screen."
)


class Kind(StrEnum):
    TEXT = "text"
    LINK = "link"
    IMAGE = "image"


@dataclass
class ShelfItem:
    id: str
    kind: Kind
    title: str
    content: str
    """Text, a web address, or an image data URL."""


class ShelfStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self.items: list[ShelfItem] = []
        if path and path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                self.items = [
                    ShelfItem(i["id"], Kind(i["kind"]), i["title"], i["content"])
                    for i in data.get("items", [])
                ][:MAXIMUM_ITEMS]
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                path.replace(path.with_suffix(".unreadable.json"))

    @classmethod
    def persistent(cls) -> "ShelfStore":
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / ".cherry"
        return cls(base / "CHERRY" / "shelf.json")

    def _add(self, kind: Kind, title: str, content: str) -> ShelfItem:
        if len(self.items) >= MAXIMUM_ITEMS:
            raise ValueError("The shelf is full. Sweep it or remove a card first.")
        item = ShelfItem(uuid.uuid4().hex, kind, " ".join(title.split())[:60], content)
        self.items.append(item)
        self.save()
        return item

    def add_text(self, text: str, title: str = "") -> ShelfItem:
        text = text.strip()
        if not text:
            raise ValueError("There is nothing to put on the shelf.")
        kind = Kind.LINK if _LINK.match(text) else Kind.TEXT
        return self._add(kind, title or text, text[:MAXIMUM_TEXT])

    def add_image(self, data_url: str, title: str = "Snip") -> ShelfItem:
        if not data_url.startswith("data:image/") or len(data_url) > MAXIMUM_IMAGE:
            raise ValueError("That picture could not be put on the shelf.")
        return self._add(Kind.IMAGE, title, data_url)

    def remove(self, item_id: str) -> None:
        self.items = [item for item in self.items if item.id != item_id]
        self.save()

    def clear(self) -> None:
        self.items = []
        self.save()

    def sweep(self) -> tuple[Attachment | None, tuple[str, ...]]:
        """The words as one attachment, and the newest pictures."""

        words = []
        pictures = [item for item in self.items if item.kind is Kind.IMAGE][-SWEPT_IMAGES:]
        for number, item in enumerate(self.items, 1):
            if item.kind is not Kind.IMAGE:
                words.append(f"[card {number}, {item.kind}] {item.content}")
            elif item in pictures:
                words.append(
                    f"[card {number}, picture '{item.title}'] attached picture "
                    f"{pictures.index(item) + 1}"
                )
        attached = Attachment("gravity shelf", "\n\n".join(words)[:30_000]) if words else None
        return attached, tuple(item.content for item in pictures)

    def save(self) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            payload = {"items": [asdict(item) for item in self.items]}
            temporary.write_text(json.dumps(payload, ensure_ascii=False), "utf-8")
            temporary.replace(self.path)
        except OSError:
            pass
