"""Counts, errors and timings of CHERRY's actions.

Only metadata is kept: a kind, a fixed action name, an outcome, a duration and an
error's type. Requests, replies, screen text, file paths and keys are never recorded.
"""

import json
import os
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path

KEPT_EVENTS = 2000
SHOWN_EVENTS = 50
MAXIMUM_LOG_BYTES = 1_000_000
BUCKET_SECONDS = 10
BUCKETS = 30
ERROR_WINDOW = 3600
LATENCY_SAMPLES = 100
LATENCY_POINTS = 30

_SAFE_NAME = re.compile(r"[^A-Za-z0-9 ._:-]+")


class Kind(StrEnum):
    REQUEST = "request"
    """One question or instruction, answered by the model."""
    TOOL = "tool"
    VOICE = "voice"
    SKILL = "skill"
    ACTION = "action"
    """Something the user did in CHERRY, such as adding a note."""


class Outcome(StrEnum):
    OK = "ok"
    ERROR = "error"
    BLOCKED = "blocked"
    """Refused by the user or by policy: not a failure of CHERRY."""


@dataclass(frozen=True, slots=True)
class Event:
    at: float
    kind: Kind
    name: str
    outcome: Outcome = Outcome.OK
    milliseconds: float | None = None
    error: str = ""


def clean(name: str, length: int = 60) -> str:
    """Names come from code and MCP servers; keep them short and plain."""

    return _SAFE_NAME.sub("_", name)[:length]


def percentile(values: list[float], share: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(share * (len(ordered) - 1))))]


class Telemetry:
    """Thread-safe. In memory unless given a file."""

    def __init__(self, path: Path | None = None, clock: Callable[[], float] = time.time) -> None:
        self.path = path
        self.clock = clock
        self.started = clock()
        self._events: deque[Event] = deque(maxlen=KEPT_EVENTS)
        self._lock = threading.Lock()
        if path and path.exists():
            self._load()

    @classmethod
    def persistent(cls) -> "Telemetry":
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / ".cherry"
        return cls(base / "CHERRY" / "events.jsonl")

    def _load(self) -> None:
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()[-KEPT_EVENTS:]
        except (OSError, UnicodeError):
            return
        for line in lines:
            try:
                data = json.loads(line)
                data["kind"], data["outcome"] = Kind(data["kind"]), Outcome(data["outcome"])
                self._events.append(Event(**data))
            except (ValueError, TypeError, KeyError):
                continue  # a half-written line

    def record(
        self,
        kind: Kind,
        name: str,
        outcome: Outcome = Outcome.OK,
        milliseconds: float | None = None,
        error: str = "",
    ) -> None:
        event = Event(
            self.clock(),
            kind,
            clean(name),
            outcome,
            None if milliseconds is None else round(max(0.0, milliseconds), 1),
            clean(error, 40),
        )
        with self._lock:
            self._events.append(event)
            self._append(event)

    def _append(self, event: Event) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self.path.exists() and self.path.stat().st_size > MAXIMUM_LOG_BYTES:
                self.path.replace(self.path.with_suffix(".previous.jsonl"))
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(asdict(event)) + "\n")
        except OSError:
            pass  # monitoring must never break the thing it watches

    def snapshot(self) -> dict:
        """Everything the dashboard shows."""

        with self._lock:
            events = list(self._events)
        now = self.clock()
        first = int(now // BUCKET_SECONDS) - BUCKETS + 1
        actions, errors = [0] * BUCKETS, [0] * BUCKETS
        for event in events:
            index = int(event.at // BUCKET_SECONDS) - first
            if 0 <= index < BUCKETS:
                actions[index] += 1
                errors[index] += event.outcome is Outcome.ERROR
        minute = [event for event in events if now - event.at <= 60]
        hour = [event for event in events if now - event.at <= ERROR_WINDOW]
        timed = [event for event in events if event.milliseconds is not None]
        requests = [e.milliseconds for e in timed if e.kind is Kind.REQUEST][-LATENCY_SAMPLES:]
        every = [event.milliseconds for event in timed][-LATENCY_SAMPLES:]
        failed_hour = sum(e.outcome is Outcome.ERROR for e in hour)
        failed_minute = sum(e.outcome is Outcome.ERROR for e in minute)
        return {
            "now": now,
            "uptime_seconds": round(now - self.started),
            "actions_last_minute": len(minute),
            "requests_last_minute": sum(e.kind is Kind.REQUEST for e in minute),
            "errors_last_minute": failed_minute,
            "errors_last_hour": failed_hour,
            "actions_last_hour": len(hour),
            "error_rate_minute": round(failed_minute / len(minute) * 100, 1) if minute else 0.0,
            "error_rate_hour": round(failed_hour / len(hour) * 100, 1) if hour else 0.0,
            "latency_ms": {
                "average": round(sum(every) / len(every), 1) if every else None,
                "request_average": round(sum(requests) / len(requests), 1) if requests else None,
                "median": percentile(every, 0.5),
                "p95": percentile(every, 0.95),
                "request_median": percentile(requests, 0.5),
                "request_p95": percentile(requests, 0.95),
            },
            "bucket_seconds": BUCKET_SECONDS,
            "buckets": [(first + i) * BUCKET_SECONDS for i in range(BUCKETS)],
            "actions": actions,
            "errors": errors,
            "recent_latency": [
                {"at": e.at, "name": e.name, "milliseconds": e.milliseconds}
                for e in timed[-LATENCY_POINTS:]
            ],
            "events": [asdict(event) for event in reversed(events[-SHOWN_EVENTS:])],
        }
