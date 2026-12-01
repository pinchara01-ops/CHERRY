"""Live portals: part of one window, mirrored into a floating box.

The picture comes from that window alone, so it keeps updating while other windows
cover it, and nothing else on screen can slip into it.
"""

import ctypes
import ipaddress
import json
import threading
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QImage, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from cherry.core.observation import Rect
from cherry.desktop.capture import exclude_from_capture
from cherry.desktop.window_capture import grab_window
from cherry.desktop.windows import ActiveWindow
from cherry.ui.movable import Mover, Positions
from cherry.ui.shelf_panel import picture_from_url

REFRESH_MILLISECONDS = 1000
WATCH_SECONDS = 1.2
SMALLEST_WIDTH, LARGEST_WIDTH = 200, 1200
MAXIMUM_REPLY = 4_000_000


@dataclass(frozen=True, slots=True)
class PortalSource:
    """A box inside a window, measured from the window's corner."""

    handle: int
    title: str
    crop: Rect


def source_for(region: Rect, windows: Sequence[ActiveWindow]) -> PortalSource | None:
    """The front-most window under the middle of the box, and the part of it boxed.

    `windows` are in front-to-back order, without CHERRY's own.
    """

    x, y = region.center
    for window in windows:
        if window.left <= x < window.right and window.top <= y < window.bottom:
            crop = Rect(
                max(region.left, window.left) - window.left,
                max(region.top, window.top) - window.top,
                min(region.right, window.right) - window.left,
                min(region.bottom, window.bottom) - window.top,
            )
            return PortalSource(window.handle, window.title, crop)
    return None


def window_corner(handle: int) -> tuple[int, int] | None:
    if not hasattr(ctypes, "windll"):
        return None
    from ctypes import wintypes

    rectangle = wintypes.RECT()
    if not ctypes.windll.user32.GetWindowRect(wintypes.HWND(handle), ctypes.byref(rectangle)):
        return None
    return rectangle.left, rectangle.top


def capture(source: PortalSource) -> QImage:
    """The boxed part as it looks now; empty if the window is minimised or gone."""

    picture = grab_window(source.handle)
    if picture.isNull():
        return picture
    crop = source.crop
    wanted = QRect(crop.left, crop.top, crop.width, crop.height).intersected(picture.rect())
    return picture.copy(wanted) if not wanted.isEmpty() else QImage()


class PortalWidget(QWidget):
    closed = Signal(object)
    share_requested = Signal(object)

    def __init__(
        self,
        title: str,
        shareable: bool,
        positions: Positions | None = None,
        name: str = "portal",
    ) -> None:
        super().__init__()
        self.setObjectName("portal")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet(
            "#portal { background: #12060c; border: 2px solid #ff6b8a; }"
            "QLabel { color: #fff4ec; font: 9pt 'Segoe UI'; }"
            "QPushButton { background: #dc3f68; color: #fff4ec; border: 0;"
            " border-radius: 6px; padding: 2px 9px; font: 600 9pt 'Segoe UI'; }"
        )
        self.heading = QLabel(title[:60])
        self.heading.setTextFormat(Qt.TextFormat.PlainText)
        self.share_button = QPushButton("Share")
        self.share_button.setVisible(shareable)
        self.share_button.clicked.connect(lambda: self.share_requested.emit(self))
        close = QPushButton("×")
        close.clicked.connect(self.close_portal)
        header = QHBoxLayout()
        header.addWidget(self.heading, 1)
        header.addWidget(self.share_button)
        header.addWidget(close)
        self.view = QLabel("Waiting for the picture...")
        self.view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 6)
        layout.addLayout(header)
        layout.addWidget(self.view, 1)
        self.view_width = 420
        self.frame = QImage()
        self.setToolTip("Drag to move; scroll to resize")
        self.mover = Mover(self, name, positions, (self.heading, self.view))

    def present(self) -> None:
        screen = QGuiApplication.primaryScreen()
        self.resize(self.view_width, 280)
        if screen:
            area = screen.availableGeometry()
            self.move(QPoint(area.right() - self.view_width - 24, area.top() + 24))
        self.mover.restore()
        self.show()
        exclude_from_capture(int(self.winId()))
        self.raise_()

    def set_frame(self, picture: QImage) -> None:
        self.frame = picture
        if picture.isNull():
            self.view.setPixmap(QPixmap())
            self.view.setText("Paused: that window is minimised or closed.")
            return
        ratio = self.devicePixelRatioF()
        scaled = QPixmap.fromImage(picture).scaledToWidth(
            round(self.view_width * ratio), Qt.TransformationMode.SmoothTransformation
        )
        scaled.setDevicePixelRatio(ratio)
        self.view.setPixmap(scaled)
        self.view.setFixedSize(scaled.deviceIndependentSize().toSize())
        self.adjustSize()

    def wheelEvent(self, event) -> None:  # noqa: N802
        step = 40 if event.angleDelta().y() > 0 else -40
        self.view_width = max(SMALLEST_WIDTH, min(LARGEST_WIDTH, self.view_width + step))
        if not self.frame.isNull():
            self.set_frame(self.frame)

    def close_portal(self) -> None:
        self.hide()
        self.closed.emit(self)


def watchable_link(link: str) -> str | None:
    """A study room link on this computer or this local network, or None."""

    parts = urlsplit(link.strip())
    try:
        address = ipaddress.ip_address(parts.hostname or "")
        port = parts.port
    except ValueError:
        return None
    segments = parts.path.strip("/").split("/")
    if (
        parts.scheme != "http"
        or parts.username
        or not port
        or not (address.is_private or address.is_loopback)
        or len(segments) != 2
        or segments[0] != "room"
    ):
        return None
    return f"http://{parts.netloc}/room/{segments[1]}"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_arguments):
        return None


class RoomWatcher(QObject):
    """Fetches a classmate's portal so it can float on this computer."""

    frame = Signal(object)
    lost = Signal()

    def __init__(self, link: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.link = link
        self._stop = threading.Event()
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoRedirect
        )

    def fetch(self, after: int) -> tuple[int, QImage | None]:
        """(version, picture); picture is None when nothing changed."""

        with self._opener.open(f"{self.link}/portal?after={after}", timeout=5) as reply:
            data = json.loads(reply.read(MAXIMUM_REPLY))
        version = int(data["version"])
        if version == after:
            return after, None
        image = data.get("image")
        picture = picture_from_url(f"data:image/jpeg;base64,{image}") if image else QImage()
        return version, picture

    def start(self) -> None:
        def run() -> None:
            version, failures = -1, 0
            while not self._stop.is_set():
                try:
                    version, picture = self.fetch(version)
                    failures = 0
                    if picture is not None and not self._stop.is_set():
                        self.frame.emit(picture)
                except (OSError, ValueError, KeyError, TypeError):
                    failures += 1
                    if failures == 4 and not self._stop.is_set():
                        self.lost.emit()
                self._stop.wait(WATCH_SECONDS)

        threading.Thread(target=run, daemon=True, name="cherry-watch").start()

    def stop(self) -> None:
        self._stop.set()


class LivePortal(QObject):
    """A widget kept up to date from a window on this computer."""

    updated = Signal(object)

    def __init__(
        self, source: PortalSource, widget: PortalWidget, parent: QObject | None = None
    ) -> None:
        super().__init__(parent)
        self.source = source
        self.widget = widget
        self.shared = False
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)

    def start(self) -> None:
        self.refresh()
        self.timer.start(REFRESH_MILLISECONDS)

    def refresh(self) -> None:
        picture = capture(self.source)
        self.widget.set_frame(picture)
        self.updated.emit(self)

    def area(self) -> Rect | None:
        """Where the mirrored part is on screen now."""

        corner = window_corner(self.source.handle)
        if not corner:
            return None
        crop = self.source.crop
        return Rect(
            corner[0] + crop.left,
            corner[1] + crop.top,
            corner[0] + crop.right,
            corner[1] + crop.bottom,
        )

    def stop(self) -> None:
        self.timer.stop()
        self.widget.hide()
