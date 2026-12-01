"""The live dashboard, served to a browser on this computer only."""

import json
import threading
from collections.abc import Callable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cherry.observability.page import PAGE
from cherry.observability.telemetry import Telemetry

PREFERRED_PORT = 8765
LOCAL_NAMES = ("127.0.0.1", "localhost")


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
        self.link = ""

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

    def stop(self) -> None:
        server, self._server = self._server, None
        if server:
            server.shutdown()
            server.server_close()
        self.link = ""

    def data(self) -> dict:
        return {**self.telemetry.snapshot(), "devices": self.devices()}

    def _handler(self) -> type[BaseHTTPRequestHandler]:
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
                if host not in LOCAL_NAMES:
                    self._send(HTTPStatus.FORBIDDEN)
                elif path == "/":
                    self._send(HTTPStatus.OK, PAGE.encode(), "text/html; charset=utf-8")
                elif path == "/data":
                    body = json.dumps(dashboard.data()).encode()
                    self._send(HTTPStatus.OK, body, "application/json")
                else:
                    self._send(HTTPStatus.NOT_FOUND)

        return Handler


class _Server(ThreadingHTTPServer):
    # Reusing an address on Windows would let two servers share the port.
    allow_reuse_address = False
