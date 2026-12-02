"""The live dashboard: on this computer, and optionally to others behind a secret link."""

import json
import secrets
import socket
import threading
from collections.abc import Callable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cherry.observability.page import PAGE
from cherry.observability.telemetry import Telemetry

PREFERRED_PORT = 8765
LOCAL_NAMES = ("127.0.0.1", "localhost")


def network_address() -> str:
    """The address other devices on this network can reach, without sending anything."""

    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("10.255.255.255", 1))  # UDP connect only picks a route
        return probe.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        probe.close()


def this_computer() -> list[dict]:
    return [{"name": "This computer (host)", "role": "user"}]


class Dashboard:
    def __init__(
        self,
        telemetry: Telemetry,
        devices: Callable[[], list[dict]] = this_computer,
        port: int = PREFERRED_PORT,
    ) -> None:
        self.telemetry = telemetry
        self.devices = devices
        self.port = port
        self._server: ThreadingHTTPServer | None = None
        self._shared: ThreadingHTTPServer | None = None
        self.link = ""
        self.shared_link = ""

    def start(self) -> str:
        if self._server:
            return self.link
        try:
            self._server = _Server(("127.0.0.1", self.port), self._handler())
        except OSError:
            self._server = _Server(("127.0.0.1", 0), self._handler())  # port in use
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.link = f"http://127.0.0.1:{self._server.server_address[1]}/"
        return self.link

    def share(self) -> str:
        """Read-only copy for other devices; only the secret link opens it."""

        if self._shared:
            return self.shared_link
        token = secrets.token_urlsafe(16)
        self._shared = _Server(("0.0.0.0", 0), self._handler(token))  # noqa: S104
        self._shared.daemon_threads = True
        threading.Thread(target=self._shared.serve_forever, daemon=True).start()
        port = self._shared.server_address[1]
        self.shared_link = f"http://{network_address()}:{port}/s/{token}/"
        return self.shared_link

    def unshare(self) -> None:
        server, self._shared = self._shared, None
        if server:
            server.shutdown()
            server.server_close()
        self.shared_link = ""

    def stop(self) -> None:
        self.unshare()
        server, self._server = self._server, None
        if server:
            server.shutdown()
            server.server_close()
        self.link = ""

    def data(self) -> dict:
        return {**self.telemetry.snapshot(), "devices": self.devices()}

    def _handler(self, token: str = "") -> type[BaseHTTPRequestHandler]:
        dashboard = self

        class Handler(BaseHTTPRequestHandler):
            timeout = 10

            def log_message(self, *_arguments) -> None:
                pass

            def _send(self, status: HTTPStatus, body: bytes = b"", kind: str = "") -> None:
                self.send_response(status)
                if kind:
                    self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def do_GET(self) -> None:  # noqa: N802
                # A web page elsewhere could point its own name at this computer;
                # only requests addressed to the local names are answered.
                host = self.headers.get("Host", "").rsplit(":", 1)[0]
                path = self.path.split("?", 1)[0]
                if token:
                    # Shared copy: the secret in the path is the only way in.
                    prefix = f"/s/{token}"
                    if path != prefix and not path.startswith(prefix + "/"):
                        self._send(HTTPStatus.NOT_FOUND)
                        return
                    path = path[len(prefix):] or "/"
                    if path == "/" and not self.path.split("?", 1)[0].endswith("/"):
                        self._send(HTTPStatus.NOT_FOUND)
                        return
                if not token and host not in LOCAL_NAMES:
                    self._send(HTTPStatus.FORBIDDEN)
                elif path == "/":
                    self._send(HTTPStatus.OK, PAGE.encode(), "text/html; charset=utf-8")
                elif path in ("/data",):
                    body = json.dumps(dashboard.data()).encode()
                    self._send(HTTPStatus.OK, body, "application/json")
                else:
                    self._send(HTTPStatus.NOT_FOUND)

        return Handler


class _Server(ThreadingHTTPServer):
    # Reusing an address on Windows would let two servers share the port.
    allow_reuse_address = False
