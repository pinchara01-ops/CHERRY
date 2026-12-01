"""A study room: classmates on the same network watch the whiteboard and highlights.

Read-only apart from "point here" taps. Nothing is shared until the host opens a
room, only what CHERRY itself drew is sent, and closing the room ends access.
"""

import json
import secrets
import socket
import threading
import time
from collections.abc import Callable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PING_INTERVAL = 0.5
MAXIMUM_BODY = 200

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer"><title>CHERRY study room</title>
<style>
body{margin:0;background:#1b0b13;color:#fff4ec;font:15px "Segoe UI",sans-serif}
header{padding:12px 18px;display:flex;justify-content:space-between;gap:10px}
main{display:grid;gap:14px;padding:0 18px 24px;align-items:start;
grid-template-columns:repeat(auto-fit,minmax(min(100%,360px),1fr))}
img{max-width:100%;border-radius:10px;border:2px solid #4d2133;display:block}
#screen{cursor:crosshair}#caption{white-space:pre-wrap;grid-column:1/-1}
.empty{color:#d3a9b6}</style></head><body>
<header><strong>CHERRY study room</strong><span id="status">Connecting...</span></header>
<main><div><img id="screen" alt="The host's highlighted screen" hidden>
<p class="empty" id="no-screen">No highlights shared yet.</p></div>
<div><img id="board" alt="The host's whiteboard" hidden>
<p class="empty" id="no-board">No whiteboard yet.</p></div>
<p id="caption"></p></main>
<script>
const base = location.pathname.replace(/\\/$/, "");
let version = -1;
async function poll(){
  try{
    const response = await fetch(base + "/state?after=" + version, {cache:"no-store"});
    if(!response.ok) throw new Error();
    const state = await response.json();
    document.getElementById("status").textContent = "Live";
    if(state.version !== version){
      version = state.version;
      for(const name of ["screen","board"]){
        const image = document.getElementById(name);
        image.hidden = !state[name];
        document.getElementById("no-" + name).hidden = !!state[name];
        if(state[name]) image.src = "data:image/png;base64," + state[name];
      }
      document.getElementById("caption").textContent = state.caption || "";
    }
  }catch(error){ document.getElementById("status").textContent = "Room closed or unreachable"; }
  setTimeout(poll, 1200);
}
document.getElementById("screen").addEventListener("click", (event) => {
  const box = event.target.getBoundingClientRect();
  fetch(base + "/point", {method:"POST", headers:{"Content-Type":"application/json"},
    body: JSON.stringify({x:(event.clientX-box.left)/box.width,
                          y:(event.clientY-box.top)/box.height})});
});
poll();
</script></body></html>"""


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


class StudyRoom:
    def __init__(self, on_point: Callable[[float, float], None] = lambda _x, _y: None) -> None:
        self.on_point = on_point
        self._lock = threading.Lock()
        self._state: dict = {"version": 0, "screen": None, "board": None, "caption": ""}
        self._server: ThreadingHTTPServer | None = None
        self._token = ""
        self._last_ping = 0.0
        self.link = ""

    @property
    def open(self) -> bool:
        return self._server is not None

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
            self._state = {"version": 0, "screen": None, "board": None, "caption": ""}

    def publish(self, **changes: str | None) -> None:
        """Update `screen`, `board` (base64 PNG) or `caption`. Ignored while closed."""

        if not self._server:
            return
        with self._lock:
            self._state.update(
                {key: value for key, value in changes.items() if key in self._state}
            )
            self._state["version"] += 1

    def _snapshot(self) -> bytes:
        with self._lock:
            return json.dumps(self._state).encode("utf-8")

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
                    self._send(HTTPStatus.OK, room._snapshot(), "application/json")
                else:
                    self._send(HTTPStatus.NOT_FOUND)

            def do_POST(self) -> None:  # noqa: N802
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    length = -1
                if self._route() != "point" or not 0 < length <= MAXIMUM_BODY:
                    self._send(HTTPStatus.NOT_FOUND)
                    return
                try:
                    data = json.loads(self.rfile.read(length))
                    x, y = float(data["x"]), float(data["y"])
                except (ValueError, KeyError, TypeError):
                    self._send(HTTPStatus.BAD_REQUEST)
                    return
                now = time.monotonic()
                if 0 <= x <= 1 and 0 <= y <= 1 and now - room._last_ping >= PING_INTERVAL:
                    room._last_ping = now
                    room.on_point(x, y)
                self._send(HTTPStatus.NO_CONTENT)

        return Handler
