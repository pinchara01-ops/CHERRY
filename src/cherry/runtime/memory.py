"""The one memory shared by every turn, optionally kept across days.

Three things are remembered: recent exchanges, a journal of tasks, and notes the
user asked CHERRY to keep. Consent to act is never saved.
"""

import json
import os
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Protocol

HISTORY_LIMIT = 10
JOURNAL_LIMIT = 40
NOTE_LIMIT = 30
NOTE_LENGTH = 200
RECALLED_TASKS = 8
STALE_AFTER = timedelta(hours=6)
CONTINUATIONS = ("continue", "next", "resume", "done", "go on", "carry on", "keep going")

Clock = Callable[[], datetime]


class TaskStatus(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"
    DONE = "done"


def _timestamp() -> str:
    return datetime.now().isoformat(timespec="seconds")


def describe_day(stamp: str, now: datetime) -> str:
    try:
        then = datetime.fromisoformat(stamp)
    except ValueError:
        return "earlier"
    days = (now.date() - then.date()).days
    clock = then.strftime("%H:%M")
    if days <= 0:
        return f"today {clock}"
    if days == 1:
        return f"yesterday {clock}"
    return f"{then.strftime('%d %b')} {clock}"


@dataclass(slots=True)
class TaskState:
    goal: str
    status: TaskStatus = TaskStatus.ACTIVE
    last_action: str | None = None
    expected_result: str | None = None
    screen_consent: bool | None = None
    started: str = field(default_factory=_timestamp)
    updated: str = field(default_factory=_timestamp)

    def describe(self) -> str:
        lines = [f"CURRENT TASK ({self.status.value}): {self.goal}"]
        if self.last_action:
            lines.append(f"Last action: {self.last_action}")
        if self.expected_result:
            lines.append(f"Expected after it: {self.expected_result}")
        return "\n".join(lines)


@dataclass(frozen=True, slots=True)
class Exchange:
    user: str
    assistant: str
    at: str = field(default_factory=_timestamp)


@dataclass(frozen=True, slots=True)
class JournalEntry:
    goal: str
    status: str
    started: str
    updated: str


class Memory(Protocol):
    """Extension point: another store, such as a searchable one, can replace this."""

    task: TaskState | None

    def history(self) -> tuple[tuple[str, str], ...]: ...

    def recall(self) -> str: ...

    def begin_turn(self, request: str) -> TaskState: ...

    def set_goal(self, goal: str) -> None: ...

    def remember(self, exchange: Exchange) -> None: ...

    def add_note(self, note: str) -> None: ...

    def clear(self) -> None: ...


class ConversationMemory:
    """Lives as long as the process."""

    def __init__(self, limit: int = HISTORY_LIMIT, clock: Clock = datetime.now) -> None:
        self.task: TaskState | None = None
        self.clock = clock
        self.notes: list[str] = []
        self.journal: list[JournalEntry] = []
        self._exchanges: deque[Exchange] = deque(maxlen=limit)
        self._lock = threading.RLock()

    def _now(self) -> str:
        return self.clock().isoformat(timespec="seconds")

    def history(self) -> tuple[tuple[str, str], ...]:
        """Recent exchanges as (user, assistant), dated when they are from another day."""

        now = self.clock()
        pairs = []
        for item in self._exchanges:
            day = describe_day(item.at, now)
            prefix = "" if day.startswith("today") else f"[{day}] "
            pairs.append((f"{prefix}{item.user}", item.assistant))
        return tuple(pairs)

    def recall(self) -> str:
        """What the model should know from before the current task."""

        now = self.clock()
        lines = [f"NOW: {now.strftime('%A %d %B %Y, %H:%M')}"]
        if self.notes:
            lines.append("NOTES THE USER ASKED YOU TO KEEP:")
            lines.extend(f"- {note}" for note in self.notes)
        current = self.task.started if self.task else None
        earlier = [entry for entry in self.journal if entry.started != current]
        if earlier:
            lines.append("EARLIER TASKS, oldest first:")
            lines.extend(
                f"- {describe_day(entry.updated, now)}: {entry.goal} ({entry.status})"
                for entry in earlier[-RECALLED_TASKS:]
            )
        return "\n".join(lines)

    def begin_turn(self, request: str) -> TaskState:
        """Keep the goal while a task is open, so "next" or a window switch stays on it."""

        with self._lock:
            if self.task is None or self.task.status is TaskStatus.DONE or self._stale(request):
                now = self._now()
                self.task = TaskState(goal=request, started=now, updated=now)
            else:
                self.task.status = TaskStatus.ACTIVE
            return self.task

    def _stale(self, request: str) -> bool:
        """An old task is dropped unless the user is evidently picking it up again."""

        if self.task is None:
            return False
        try:
            idle = self.clock() - datetime.fromisoformat(self.task.updated)
        except ValueError:
            return True
        words = request.strip().casefold()
        return idle > STALE_AFTER and not words.startswith(CONTINUATIONS)

    def set_goal(self, goal: str) -> None:
        """A different goal is a different task, so earlier consent does not carry over."""

        with self._lock:
            if self.task is None or self.task.goal != goal:
                now = self._now()
                self.task = TaskState(goal=goal, started=now, updated=now)

    def remember(self, exchange: Exchange) -> None:
        with self._lock:
            now = self._now()
            self._exchanges.append(Exchange(exchange.user, exchange.assistant, now))
            if self.task:
                self.task.updated = now
                self._journal(self.task)
            self._save()

    def _journal(self, task: TaskState) -> None:
        entry = JournalEntry(task.goal[:NOTE_LENGTH], task.status.value, task.started, task.updated)
        # Goals started within the same second are told apart by their wording.
        self.journal = [
            item
            for item in self.journal
            if (item.started, item.goal) != (entry.started, entry.goal)
        ]
        self.journal.append(entry)
        del self.journal[:-JOURNAL_LIMIT]

    def add_note(self, note: str) -> None:
        note = " ".join(note.split())[:NOTE_LENGTH]
        with self._lock:
            if not note or note in self.notes:
                return
            self.notes.append(note)
            del self.notes[:-NOTE_LIMIT]
            self._save()

    def remove_note(self, note: str) -> None:
        with self._lock:
            if note in self.notes:
                self.notes.remove(note)
                self._save()

    def clear(self) -> None:
        """Start a new task. Notes and the task journal are kept."""

        with self._lock:
            self.task = None
            self._exchanges.clear()
            self._save()

    def forget_everything(self) -> None:
        with self._lock:
            self.task = None
            self._exchanges.clear()
            self.notes = []
            self.journal = []
            self._save()

    def _save(self) -> None:
        """Nothing to write for an in-process memory."""


def default_memory_path() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    base_directory = Path(local_app_data) if local_app_data else Path.home() / ".cherry"
    return base_directory / "CHERRY" / "memory.json"


class PersistentMemory(ConversationMemory):
    """The same memory, saved to a local JSON file after every change."""

    def __init__(
        self,
        path: Path | None = None,
        limit: int = HISTORY_LIMIT,
        clock: Clock = datetime.now,
    ) -> None:
        super().__init__(limit, clock)
        self.path = path or default_memory_path()
        self.save_error: str | None = None
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            exchanges = [Exchange(**item) for item in data.get("exchanges", [])]
            journal = [JournalEntry(**item) for item in data.get("journal", [])]
            notes = [str(note) for note in data.get("notes", [])]
            saved = data.get("task")
            task = None
            if saved:
                task = TaskState(**{**saved, "status": TaskStatus(saved["status"])})
                task.screen_consent = None
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            # Keep the unreadable file for inspection and start fresh.
            self.path.replace(self.path.with_suffix(".unreadable.json"))
            return
        self._exchanges.extend(exchanges)
        self.journal = journal[-JOURNAL_LIMIT:]
        self.notes = notes[-NOTE_LIMIT:]
        self.task = task

    def _save(self) -> None:
        task = None
        if self.task:
            task = asdict(self.task)
            task.pop("screen_consent")
        payload = {
            "version": 1,
            "task": task,
            "exchanges": [asdict(item) for item in self._exchanges],
            "journal": [asdict(item) for item in self.journal],
            "notes": self.notes,
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False), "utf-8")
            temporary.replace(self.path)
            self.save_error = None
        except OSError as error:
            # A full or locked disk must not undo a turn that already happened.
            self.save_error = str(error)
