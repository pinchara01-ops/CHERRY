"""A study room: classmates on the same network watch what CHERRY shares.

Guests can watch and tap to point. While the host allows ghost hands they can also
show a pointer and sketch over the shared picture. Nothing they send is ever
clicked or typed. Nothing is shared until the host opens a room, and closing the
room ends access.
"""

import json
import re
import secrets
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cherry.sharing.page import PAGE

PING_INTERVAL = 0.5
POINTER_INTERVAL = 0.05
STROKE_INTERVAL = 0.4
GUEST_MEMORY_SECONDS = 30
MAXIMUM_GUESTS = 6
MAXIMUM_STROKE_POINTS = 200
BODY_LIMITS = {"point": 200, "pointer": 300, "stroke": 8000}
TARGETS = ("screen", "portal")

_GUEST_ID = re.compile(r"^[a-z0-9]{4,16}$")


@dataclass(frozen=True, slots=True)
class GhostInput:
    guest: str
    name: str
    target: str
    """Which shared picture: "screen" or "portal"."""
    points: tuple[tuple[float, float], ...]
    """Fractions of that picture."""


def clean_name(name: object) -> str:
    """Guests name themselves, so only plain letters, digits and spaces survive."""

    kept = "".join(c for c in str(name) if c.isalnum() or c in " -_")
    return " ".join(kept.split())[:20] or "Classmate"


def _fraction(value: object) -> float:
    number = float(value)  # type: ignore[arg-type]
    if not 0 <= number <= 1:
        raise ValueError("outside the picture")
    return number


def parse_ghost(route: str, data: dict) -> GhostInput:
    guest = str(data["id"])
    target = data["on"]
    if not _GUEST_ID.match(guest) or target not in TARGETS:
        raise ValueError("unknown guest or picture")
    if route == "pointer":
        points = ((_fraction(data["x"]), _fraction(data["y"])),)
    else:
        raw = data["points"]
        if not isinstance(raw, list) or not 2 <= len(raw) <= MAXIMUM_STROKE_POINTS:
            raise ValueError("a sketch needs 2 to 200 points")
        points = tuple((_fraction(x), _fraction(y)) for x, y in raw)
    return GhostInput(guest, clean_name(data.get("name", "")), target, points)


def local_address() -> str:
    """This computer's address on the local network."""

    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 9))  # nothing is sent; it only picks the interface
        return probe.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        probe.close()


def _empty_state() -> dict:
    return {"version": 0, "screen": None, "board": None, "caption": ""}


class StudyRoom:
    def __init__(self, on_point: Callable[[float, float], None] = lambda _x, _y: None) -> None:
        self.on_point = on_point
        self.on_pointer: Callable[[GhostInput], None] = lambda _input: None
        self.on_stroke: Callable[[GhostInput], None] = lambda _input: None
        self._lock = threading.Lock()
        self._state = _empty_state()
        self._portal: dict = {"version": 0, "image": None}
        self._server: ThreadingHTTPServer | None = None
        self._token = ""
        self._last_ping = 0.0
        self._ghosts_until = 0.0
        self._guests: dict[str, dict[str, float]] = {}
        self._viewers: dict[str, float] = {}
        self.link = ""

    @property
    def open(self) -> bool:
        return self._server is not None

    @property
    def ghosts_allowed(self) -> bool:
        return self.open and time.monotonic() < self._ghosts_until

    def allow_ghosts(self, seconds: float) -> None:
        """Let guests show pointers and sketches for a while; 0 stops them."""

        with self._lock:
            self._ghosts_until = time.monotonic() + seconds if seconds > 0 else 0.0
            self._guests.clear()

    def start(self, host: str = "0.0.0.0", address: str | None = None) -> str:
        if self._server:
            return self.link
        self._token = secrets.token_urlsafe(18)
        self._server = ThreadingHTTPServer((host, 0), self._handler())
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        port = self._server.server_address[1]
        shown = address or (local_address() if host == "0.0.0.0" else host)
        self.link = f"http://{shown}:{port}/room/{self._token}"
        return self.link

    def stop(self) -> None:
        server, self._server = self._server, None
        if server:
            server.shutdown()
            server.server_close()
        self.link = ""
        with self._lock:
            self._state = _empty_state()
            self._portal = {"version": 0, "image": None}
            self._ghosts_until = 0.0
            self._guests.clear()
            self._viewers.clear()

    def viewers(self, within: float = GUEST_MEMORY_SECONDS) -> list[str]:
        """Addresses of the devices that looked at the room recently."""

        now = time.monotonic()
        with self._lock:
            return sorted(a for a, seen in self._viewers.items() if now - seen <= within)

    def _seen(self, address: str) -> None:
        with self._lock:
            self._viewers[address] = time.monotonic()

    def publish(self, **changes: str | None) -> None:
        """Update `screen`, `board` (base64 PNG) or `caption`. Ignored while closed."""

        if not self._server:
            return
        with self._lock:
            self._state.update(
                {key: value for key, value in changes.items() if key in self._state}
            )
            self._state["version"] += 1

    def publish_portal(self, image: str | None) -> None:
        """The live portal's newest picture (base64 JPEG), or None to take it down."""

        if not self._server:
            return
        with self._lock:
            if image != self._portal["image"]:
                self._portal = {"version": self._portal["version"] + 1, "image": image}

    def _snapshot(self) -> bytes:
        with self._lock:
            state = {
                **self._state,
                "portal_version": self._portal["version"],
                "portal": self._portal["image"] is not None,
                "ghosts": time.monotonic() < self._ghosts_until,
            }
        return json.dumps(state).encode("utf-8")

    def _portal_snapshot(self, after: str) -> bytes:
        with self._lock:
            if after == str(self._portal["version"]):
                return json.dumps({"version": self._portal["version"]}).encode()
            return json.dumps(self._portal).encode()

    def _admit(self, guest: str, route: str, interval: float) -> bool:
        """Limit how many guests there are and how fast each may send."""

        now = time.monotonic()
        with self._lock:
            self._guests = {
                key: seen
                for key, seen in self._guests.items()
                if now - max(seen.values()) < GUEST_MEMORY_SECONDS
            }
            if guest not in self._guests and len(self._guests) >= MAXIMUM_GUESTS:
                return False
            seen = self._guests.setdefault(guest, {})
            if now - seen.get(route, -interval) < interval:
                return False
            seen[route] = now
        return True

    def _receive(self, route: str, body: bytes) -> HTTPStatus:
        try:
            data = json.loads(body)
            if route == "point":
                x, y = _fraction(data["x"]), _fraction(data["y"])
            else:
                if not self.ghosts_allowed:
                    return HTTPStatus.FORBIDDEN
                ghost = parse_ghost(route, data)
        except (ValueError, KeyError, TypeError):
            return HTTPStatus.BAD_REQUEST
        if route == "point":
            now = time.monotonic()
            if now - self._last_ping >= PING_INTERVAL:
                self._last_ping = now
                self.on_point(x, y)
        elif route == "pointer":
            if self._admit(ghost.guest, route, POINTER_INTERVAL):
                self.on_pointer(ghost)
        elif self._admit(ghost.guest, route, STROKE_INTERVAL):
            self.on_stroke(ghost)
        return HTTPStatus.NO_CONTENT

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        room = self

        class Handler(BaseHTTPRequestHandler):
            timeout = 10

            def log_message(self, *_arguments) -> None:
                pass  # Request lines contain the room's secret.

            def _route(self) -> str | None:
                path = self.path.split("?", 1)[0]
                prefix = "/room/"
                if not path.startswith(prefix):
                    return None
                token, _, rest = path[len(prefix) :].partition("/")
                if not secrets.compare_digest(token.encode(), room._token.encode()):
                    return None
                return rest

            def _send(self, status: HTTPStatus, body: bytes = b"", kind: str = "") -> None:
                self.send_response(status)
                if kind:
                    self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def do_GET(self) -> None:  # noqa: N802
                route = self._route()
                if route == "":
                    self._send(HTTPStatus.OK, PAGE.encode(), "text/html; charset=utf-8")
                elif route == "state":
                    room._seen(self.client_address[0])
                    self._send(HTTPStatus.OK, room._snapshot(), "application/json")
                elif route == "portal":
                    after = self.path.partition("?after=")[2]
                    self._send(HTTPStatus.OK, room._portal_snapshot(after), "application/json")
                else:
                    self._send(HTTPStatus.NOT_FOUND)

            def do_POST(self) -> None:  # noqa: N802
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    length = -1
                route = self._route()
                if route not in BODY_LIMITS or not 0 < length <= BODY_LIMITS[route]:
                    self._send(HTTPStatus.NOT_FOUND)
                    return
                self._send(room._receive(route, self.rfile.read(length)))

        return Handler
