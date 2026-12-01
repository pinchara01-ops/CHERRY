"""The gravity shelf, live portals, ghost hands and the flow shield."""

import time
from collections.abc import Callable

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QInputDialog, QMessageBox

from cherry.core.observation import Rect
from cherry.desktop.capture import grab_screen_region, hidden_from_own_capture
from cherry.desktop.stuck import idle_seconds
from cherry.desktop.windows import get_active_window, list_visible_windows
from cherry.runtime.flow import FlowChange, FlowDetector
from cherry.runtime.shelf import SWEEP_REQUEST, ShelfStore
from cherry.sharing.room import GhostInput, StudyRoom
from cherry.ui.frost import FrostOverlay
from cherry.ui.ghost import GhostLayer, place
from cherry.ui.movable import Positions
from cherry.ui.portal import (
    LivePortal,
    PortalWidget,
    RoomWatcher,
    source_for,
    watchable_link,
)
from cherry.ui.region import RegionPicker
from cherry.ui.shelf_panel import ShelfPanel, picture_url

GHOST_MINUTES = 10
MAXIMUM_PORTAL_EDGE = 1280


def jpeg(picture: QImage) -> str | None:
    """Base64 JPEG small enough to resend every second."""

    if picture.width() > MAXIMUM_PORTAL_EDGE:
        picture = picture.scaledToWidth(MAXIMUM_PORTAL_EDGE)
    url = picture_url(picture)
    return url.split(",", 1)[1] if url else None


def describe_mark(name: str, points: tuple[tuple[float, float], ...]) -> str:
    """What a classmate sketched, as a question about fractions of the picture."""

    xs, ys = [x for x, _ in points], [y for _, y in points]
    return (
        f"My classmate {name} drew on my screen to mark a spot: its middle is about "
        f"{round(50 * (min(xs) + max(xs)))}% from the left and "
        f"{round(50 * (min(ys) + max(ys)))}% from the top of this window, and it spans "
        f"{round(100 * (max(xs) - min(xs)))}% by {round(100 * (max(ys) - min(ys)))}%. "
        "Say what is there, how to use or fix it, and point at it."
    )


class Extras(QObject):
    ghost_moved = Signal(object)
    ghost_drawn = Signal(object)

    def __init__(
        self,
        room: StudyRoom,
        shelf: ShelfStore,
        positions: Positions,
        *,
        notice: Callable[[str], None],
        ask: Callable[..., None],
        screen_area: Callable[[], Rect | None],
        focus_changed: Callable[[bool], None],
        record: Callable[[str], None] = lambda _name: None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.record = record
        self.room = room
        self.positions = positions
        self.notice = notice
        self.ask = ask
        """Start a turn: ask(prompt, attached=None, images=())."""
        self.screen_area = screen_area
        self.focus_changed = focus_changed

        self.shelf = ShelfPanel(shelf, positions)
        self.shelf.sweep_requested.connect(self.sweep)
        self.shelf.snip_requested.connect(self.snip)
        self.shelf.clear_requested.connect(self.clear_shelf)
        self.shelf.problem.connect(notice)

        self.picker: RegionPicker | None = None
        self.portals: list[LivePortal] = []
        self.watched: list[tuple[PortalWidget, RoomWatcher]] = []

        self.ghosts = GhostLayer()
        room.on_pointer = self.ghost_moved.emit
        room.on_stroke = self.ghost_drawn.emit
        self.ghost_moved.connect(self.show_ghost)
        self.ghost_drawn.connect(self.show_stroke)
        self.last_mark = ""

        self.flow = FlowDetector()
        self.frost = FrostOverlay()
        self.shield_on = False
        self.held = 0
        self.flow_timer = QTimer(self)
        self.flow_timer.timeout.connect(self.poll_flow)
        self.pointer_position: Callable[[], tuple[int, int]] = lambda: (0, 0)

    # --- gravity shelf --------------------------------------------------

    def toggle_shelf(self) -> None:
        if self.shelf.isVisible():
            self.shelf.hide()
        else:
            self.shelf.present()
            self.record("shelf opened")

    def sweep(self) -> None:
        attached, images = self.shelf.store.sweep()
        if not attached and not images:
            self.notice("Put something on the shelf first.")
            return
        self.record("shelf swept")
        self.ask(SWEEP_REQUEST, attached, images)

    def clear_shelf(self) -> None:
        if not self.shelf.store.items:
            return
        answer = QMessageBox.question(
            None, "Clear the shelf", "Remove every card from the shelf? This cannot be undone."
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.shelf.store.clear()
            self.shelf.refresh()

    def _pick(self, instruction: str, done: Callable[[Rect], None]) -> None:
        if self.picker and self.picker.isVisible():
            return
        self.picker = RegionPicker(instruction)
        self.picker.picked.connect(done)
        self.picker.begin()

    def snip(self) -> None:
        def take(region: Rect) -> None:
            with hidden_from_own_capture():
                picture = grab_screen_region(region)
            self.shelf.add_image(picture)
            self.record("screen snipped")

        self._pick("Drag a box to put it on the shelf", take)

    # --- live portals ---------------------------------------------------

    def new_portal(self) -> None:
        self._pick("Drag a box over part of a window to mirror it", self.open_portal)

    def open_portal(self, region: Rect) -> LivePortal | None:
        import os

        windows = [w for w in list_visible_windows() if w.process_id != os.getpid()]
        source = source_for(region, windows)
        if not source:
            self.notice("There is no window there to mirror.")
            return None
        widget = PortalWidget(
            f"Portal: {source.title}", True, self.positions, f"portal-{len(self.portals)}"
        )
        portal = LivePortal(source, widget, self)
        portal.updated.connect(self._publish_portal)
        widget.closed.connect(lambda _widget: self.close_portal(portal))
        widget.share_requested.connect(lambda _widget: self.toggle_share(portal))
        self.portals.append(portal)
        self.record("portal opened")
        widget.present()
        portal.start()
        return portal

    def toggle_share(self, portal: LivePortal) -> None:
        if portal.shared:
            self._unshare(portal)
            return
        if not self.room.open:
            self.notice("Open a study room first, then press Share.")
            return
        answer = QMessageBox.question(
            None,
            "Share this portal",
            f"Everyone in the study room will see this part of\n\n{portal.source.title}\n\n"
            "live, even while you cover it, until you stop sharing or close it.\n\nShare it?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        for other in self.portals:
            if other.shared:
                self._unshare(other)
        portal.shared = True
        portal.widget.share_button.setText("Stop sharing")
        self.record("portal shared")
        self._publish_portal(portal)

    def _unshare(self, portal: LivePortal) -> None:
        portal.shared = False
        portal.widget.share_button.setText("Share")
        self.room.publish_portal(None)

    def _publish_portal(self, portal: LivePortal) -> None:
        if portal.shared:
            frame = portal.widget.frame
            self.room.publish_portal(None if frame.isNull() else jpeg(frame))

    def close_portal(self, portal: LivePortal) -> None:
        if portal.shared:
            self._unshare(portal)
        portal.stop()
        if portal in self.portals:
            self.portals.remove(portal)

    def watch_room(self) -> None:
        link, accepted = QInputDialog.getText(
            None, "Watch a classmate's portal", "Paste their study room link:"
        )
        if accepted and link.strip():
            self.watch(link)

    def watch(self, link: str) -> bool:
        checked = watchable_link(link)
        if not checked:
            self.notice("That is not a study room link on this network.")
            return False
        widget = PortalWidget("Classmate's portal", False, self.positions, "watched")
        watcher = RoomWatcher(checked, self)
        watcher.frame.connect(widget.set_frame)
        watcher.lost.connect(lambda: widget.view.setText("The room closed or is unreachable."))
        entry = (widget, watcher)

        def close(_widget) -> None:
            watcher.stop()
            if entry in self.watched:
                self.watched.remove(entry)

        widget.closed.connect(close)
        self.watched.append(entry)
        widget.present()
        watcher.start()
        self.record("classmate portal watched")
        return True

    def room_closed(self) -> None:
        for portal in self.portals:
            if portal.shared:
                self._unshare(portal)
        self.ghosts.clear()
        self.last_mark = ""

    # --- ghost hands ----------------------------------------------------

    def _target_area(self, target: str) -> Rect | None:
        if target == "screen":
            return self.screen_area()
        return next((p.area() for p in self.portals if p.shared), None)

    def show_ghost(self, ghost: GhostInput) -> None:
        area = self._target_area(ghost.target)
        # While focused, pointers are dropped rather than replayed late.
        if area and self.room.ghosts_allowed and not self.flow.focused:
            self.ghosts.move_cursor(ghost.guest, ghost.name, place(area, *ghost.points[0]))

    def show_stroke(self, ghost: GhostInput) -> None:
        area = self._target_area(ghost.target)
        if not area or not self.room.ghosts_allowed:
            return
        self.last_mark = describe_mark(ghost.name, ghost.points)
        self.record("classmate sketch")
        if self.flow.focused:
            self.held += 1
            return
        points = tuple(place(area, x, y) for x, y in ghost.points)
        self.ghosts.add_stroke(ghost.guest, ghost.name, points)

    def set_ghosts(self, allowed: bool) -> None:
        self.room.allow_ghosts(GHOST_MINUTES * 60 if allowed else 0)
        self.record("ghost hands allowed" if allowed else "ghost hands stopped")
        if not allowed:
            self.ghosts.clear()

    def explain_mark(self) -> None:
        if not self.last_mark:
            self.notice("Nobody has drawn anything yet.")
            return
        self.ask(self.last_mark)

    # --- flow shield ----------------------------------------------------

    def set_shield(self, on: bool) -> None:
        self.shield_on = on
        if on:
            self.flow.reset()
            self.flow_timer.start(1000)
        else:
            self.flow_timer.stop()
            if self.flow.focused:
                self._leave_focus()
            self.flow.reset()

    def poll_flow(self) -> None:
        active = get_active_window()
        change = self.flow.update(
            active.handle if active else None, idle_seconds(), self.pointer_position()
        )
        if change is FlowChange.ENTERED:
            self.focused_since = time.monotonic()
            self.frost.present()
            self.focus_changed(True)
        elif change is FlowChange.LEFT:
            self._leave_focus()

    def _leave_focus(self) -> None:
        self.flow.focused = False
        self.frost.hide()
        held, self.held = self.held, 0
        self.focus_changed(False)
        if held:
            self.notice(
                f"While you were focused, classmates drew {held} time(s). "
                "Press 'Explain what they marked' to see the last one."
            )
