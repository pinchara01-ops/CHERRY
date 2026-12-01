"""Sticky notes and reminders, saved on this computer."""

import json
import os
import re
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

MAXIMUM_NOTES = 40
MAXIMUM_TEXT = 2000
MAXIMUM_MINUTES = 60 * 24 * 30

_ASKS = re.compile(
    r"\b(sticky|note|notes|jot|pin|remind|reminder|write (this|that|it) down|"
    r"don'?t let me forget|timer)\b",
    re.IGNORECASE,
)


def user_asked_for_note(request: str) -> bool:
    """Only the user's own words can create a note or reminder."""

    return bool(_ASKS.search(request))


@dataclass
class Note:
    id: str
    text: str
    due: str | None = None
    x: int | None = None
    y: int | None = None

    def due_time(self) -> datetime | None:
        try:
            return datetime.fromisoformat(self.due) if self.due else None
        except ValueError:
            return None


class Notebook:
    def __init__(
        self, path: Path | None = None, clock: Callable[[], datetime] = datetime.now
    ) -> None:
        self.path = path
        self.clock = clock
        self.notes: list[Note] = []
        if path and path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                self.notes = [Note(**item) for item in data.get("notes", [])][:MAXIMUM_NOTES]
            except (OSError, ValueError, TypeError, AttributeError):
                path.replace(path.with_suffix(".unreadable.json"))

    @classmethod
    def persistent(cls) -> "Notebook":
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / ".cherry"
        return cls(base / "CHERRY" / "notes.json")

    def add(self, text: str, minutes: float | None = None) -> Note:
        text = text.strip()[:MAXIMUM_TEXT]
        if not text:
            raise ValueError("A note needs some text.")
        if len(self.notes) >= MAXIMUM_NOTES:
            raise ValueError("You have the maximum number of notes. Delete one first.")
        note = Note(uuid.uuid4().hex, text)
        if minutes is not None:
            self._schedule(note, minutes)
        self.notes.append(note)
        self.save()
        return note

    def _schedule(self, note: Note, minutes: float | None) -> None:
        if minutes is None:
            note.due = None
            return
        minutes = min(MAXIMUM_MINUTES, max(0.1, minutes))
        note.due = (self.clock() + timedelta(minutes=minutes)).isoformat(timespec="seconds")

    def remind(self, note: Note, minutes: float | None) -> None:
        self._schedule(note, minutes)
        self.save()

    def delete(self, note: Note) -> None:
        self.notes = [item for item in self.notes if item.id != note.id]
        self.save()

    def take_due(self, late_by: float = 0) -> list[Note]:
        """Reminders that have arrived (at least `late_by` seconds ago), each once."""

        now = self.clock() - timedelta(seconds=late_by)
        due = [note for note in self.notes if (when := note.due_time()) and when <= now]
        for note in due:
            note.due = None
        if due:
            self.save()
        return due

    def save(self) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            payload = {"notes": [asdict(note) for note in self.notes]}
            temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False), "utf-8")
            temporary.replace(self.path)
        except OSError:
            pass  # The note stays on screen even if the disk is full.
