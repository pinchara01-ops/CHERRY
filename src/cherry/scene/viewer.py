"""Serves the newest 3D scene to a browser on this computer only."""

import json
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from cherry.core.board import Board
from cherry.scene.page import PAGE

LOCAL_NAMES = ("127.0.0.1", "localhost")
THREE = Path(__file__).with_name("three.min.js")


def scene_data(board: Board, version: int) -> dict:
    return {
        "version": version,
        "title": board.title,
        "solids": [
            {
                "id": solid.id,
                "shape": solid.shape,
                "position": list(solid.position),
                "size": list(solid.size),
                "colour": solid.colour,
                "label": solid.label,
                "detail": solid.detail,
                "spin": solid.spin,
            }
            for solid in board.solids
        ],
        "edges": [
            {"source": edge.source, "target": edge.target, "label": edge.label}
            for edge in board.edges
        ],
    }


class SceneViewer:
    def __init__(self, port: int = 0) -> None:
        self.port = port
        self._server: ThreadingHTTPServer | None = None
        self._lock = threading.Lock()
        self._board: Board | None = None
        self._version = 0
        self.link = ""

    def start(self) -> str:
        if self._server:
            return self.link
        self._server = _Server(("127.0.0.1", self.port), self._handler())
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

    def present(self, board: Board) -> str:
        """Make `board` the scene the open page shows; returns the page's address."""

        with self._lock:
            self._board = board
            self._version += 1
        return self.start()

    def _data(self) -> bytes:
        with self._lock:
            board, version = self._board, self._version
        if not board:
            return b"{}"
        return json.dumps(scene_data(board, version)).encode()

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        viewer = self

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
                # A web page elsewhere could point its own name at this computer.
                host = self.headers.get("Host", "").rsplit(":", 1)[0]
                path = self.path.split("?", 1)[0]
                if host not in LOCAL_NAMES:
                    self._send(HTTPStatus.FORBIDDEN)
                elif path == "/":
                    self._send(HTTPStatus.OK, PAGE.encode(), "text/html; charset=utf-8")
                elif path == "/three.min.js":
                    try:
                        body = THREE.read_bytes()
                    except OSError:
                        self._send(HTTPStatus.NOT_FOUND)
                        return
                    self._send(HTTPStatus.OK, body, "text/javascript; charset=utf-8")
                elif path == "/scene.json":
                    self._send(HTTPStatus.OK, viewer._data(), "application/json")
                else:
                    self._send(HTTPStatus.NOT_FOUND)

        return Handler


class _Server(ThreadingHTTPServer):
    allow_reuse_address = False
