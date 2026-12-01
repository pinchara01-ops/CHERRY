import asyncio
import json
import urllib.error
import urllib.request

from PySide6.QtCore import QMimeData, QRect, QUrl
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from cherry.core.observation import Rect
from cherry.desktop.fake import FakeDesktop
from cherry.desktop.windows import ActiveWindow
from cherry.providers.client import ModelTurn
from cherry.runtime.flow import FlowChange, FlowDetector
from cherry.runtime.memory import ConversationMemory
from cherry.runtime.pipeline import TurnPipeline
from cherry.runtime.shelf import Kind, ShelfStore
from cherry.sharing.room import StudyRoom, clean_name
from cherry.ui.extras import Extras, describe_mark
from cherry.ui.movable import Positions
from cherry.ui.portal import RoomWatcher, source_for, watchable_link
from cherry.ui.region import to_physical
from cherry.ui.shelf_panel import ShelfPanel, picture_url


def application() -> QApplication:
    return QApplication.instance() or QApplication([])


def picture(colour: str = "red") -> QImage:
    image = QImage(40, 30, QImage.Format.Format_RGB32)
    image.fill(QColor(colour))
    return image


# --- gravity shelf ---


def test_the_shelf_keeps_cards_and_sweeps_words_and_pictures(tmp_path) -> None:
    application()
    store = ShelfStore(tmp_path / "shelf.json")
    store.add_text("F = ma")
    store.add_text("https://example.org/notes")
    store.add_image(picture_url(picture()))

    reloaded = ShelfStore(tmp_path / "shelf.json")
    assert [item.kind for item in reloaded.items] == [Kind.TEXT, Kind.LINK, Kind.IMAGE]
    attached, images = reloaded.sweep()
    assert "F = ma" in attached.content and "attached picture 1" in attached.content
    assert len(images) == 1 and images[0].startswith("data:image/jpeg;base64,")


def test_dropped_things_become_cards_and_secrets_are_refused(tmp_path) -> None:
    application()
    panel = ShelfPanel(ShelfStore())
    problems = []
    panel.problem.connect(problems.append)
    (tmp_path / "notes.txt").write_text("Revise chapter 2", encoding="utf-8")
    (tmp_path / ".env").write_text("KEY=1", encoding="utf-8")

    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(tmp_path / name)) for name in ("notes.txt", ".env")])
    panel.accept_drop(data)
    text = QMimeData()
    text.setText("dragged sentence")
    panel.accept_drop(text)

    contents = [item.content for item in panel.store.items]
    assert contents == ["Revise chapter 2", "dragged sentence"]
    assert problems and "keys or passwords" in problems[0]


class Session:
    def __init__(self) -> None:
        self.references = ()

    async def start(self, *_arguments, references=()) -> ModelTurn:
        self.references = tuple(references)
        return ModelTurn("Report. [POINT:none]", ())


def test_swept_pictures_reach_the_model() -> None:
    session = Session()
    pipeline = TurnPipeline(lambda: session, FakeDesktop(), ConversationMemory())

    asyncio.run(pipeline.run("sweep", images=("data:image/jpeg;base64,AAAA",)))

    assert session.references == ("data:image/jpeg;base64,AAAA",)


# --- portals ---


def window(handle: int, left: int, top: int, right: int, bottom: int) -> ActiveWindow:
    return ActiveWindow(handle, f"w{handle}", 1, None, left, top, right, bottom)


def test_a_portal_takes_the_front_window_and_stays_inside_it() -> None:
    windows = [window(1, 100, 100, 400, 400), window(2, 0, 0, 900, 900)]

    source = source_for(Rect(150, 150, 600, 350), [window(1, 100, 100, 800, 400)])
    assert source.crop == Rect(50, 50, 500, 250)
    assert source_for(Rect(120, 120, 200, 200), windows).handle == 1
    assert source_for(Rect(80, 120, 200, 200), windows).crop.left == 0
    assert source_for(Rect(2000, 2000, 2100, 2100), windows) is None
    physical = to_physical(QRect(10, 20, 100, 50), QRect(0, 0, 800, 600), 1.5)
    assert physical == Rect(15, 30, 165, 105)


def test_only_local_room_links_can_be_watched() -> None:
    assert watchable_link(" http://192.168.1.5:5000/room/abc ")
    assert watchable_link("http://127.0.0.1:5000/room/abc")
    for bad in (
        "https://192.168.1.5:5000/room/abc",
        "http://8.8.8.8:80/room/abc",
        "http://example.org:80/room/abc",
        "http://user@10.0.0.1:80/room/abc",
        "http://10.0.0.1:80/other/abc",
        "file:///c:/windows",
    ):
        assert watchable_link(bad) is None, bad


def test_a_watcher_receives_the_hosts_portal() -> None:
    application()
    room = StudyRoom()
    link = room.start(host="127.0.0.1")
    try:
        watcher = RoomWatcher(link)
        room.publish_portal(picture_url(picture("blue")).split(",", 1)[1])
        version, seen = watcher.fetch(-1)
        assert seen.width() == 40 and seen.pixelColor(5, 5).blue() > 200
        assert watcher.fetch(version) == (version, None)
        room.publish_portal(None)
        assert watcher.fetch(version)[1].isNull()
    finally:
        room.stop()


# --- ghost hands ---


def post(url: str, body: dict) -> int:
    request = urllib.request.Request(url, data=json.dumps(body).encode())
    try:
        with urllib.request.urlopen(request, timeout=5) as reply:
            return reply.status
    except urllib.error.HTTPError as error:
        return error.code


def test_ghost_hands_work_only_while_the_host_allows_them() -> None:
    room = StudyRoom()
    moves, strokes = [], []
    room.on_pointer, room.on_stroke = moves.append, strokes.append
    link = room.start(host="127.0.0.1")
    move = {"id": "guest001", "name": "Asha<script>", "on": "screen", "x": 0.5, "y": 0.5}
    stroke = {"id": "guest001", "name": "", "on": "portal", "points": [[0, 0], [0.2, 0.2]]}
    try:
        assert post(f"{link}/pointer", move) == 403 and not moves
        room.allow_ghosts(60)
        assert post(f"{link}/pointer", move) == 204
        assert moves[0].name == "Ashascript" and moves[0].points == ((0.5, 0.5),)
        assert post(f"{link}/stroke", stroke) == 204 and strokes[0].name == "Classmate"
        assert post(f"{link}/pointer", {**move, "x": 3}) == 400
        assert post(f"{link}/pointer", {**move, "on": "desktop"}) == 400
        room.allow_ghosts(60)  # forgets who was here
        moves.clear()
        for number in range(10):
            post(f"{link}/pointer", {**move, "id": f"guest{number:03d}"})
        assert len(moves) == 6
        room.allow_ghosts(0)
        assert post(f"{link}/stroke", stroke) == 403 and len(strokes) == 1
    finally:
        room.stop()
    assert clean_name("  \n ") == "Classmate"


def make_extras(room: StudyRoom, asked: list) -> Extras:
    return Extras(
        room,
        ShelfStore(),
        Positions(),
        notice=lambda _text: None,
        ask=lambda *a: asked.append(a),
        screen_area=lambda: Rect(100, 100, 900, 700),
        focus_changed=lambda _on: None,
    )


def test_a_sketch_is_drawn_on_the_host_and_can_be_explained() -> None:
    app = application()
    room = StudyRoom()
    room.start(host="127.0.0.1")
    asked: list = []
    extras = make_extras(room, asked)
    sketch = {
        "id": "guest001",
        "name": "Asha",
        "on": "screen",
        "points": [[0.25, 0.5], [0.75, 0.5]],
    }
    try:
        extras.set_ghosts(True)
        room._receive("stroke", json.dumps(sketch).encode())
        app.processEvents()
        assert extras.ghosts.strokes[0][1].points == ((300, 400), (700, 400))
        extras.explain_mark()
        assert "Asha" in asked[0][0] and "50% from the left" in asked[0][0]
        extras.set_ghosts(False)
        assert not extras.ghosts.strokes
    finally:
        room.stop()
    assert "20% by 0%" in describe_mark("B", ((0.1, 0.1), (0.3, 0.1)))


# --- flow shield ---


def test_steady_typing_raises_the_shield_and_a_pause_lowers_it() -> None:
    detector = FlowDetector(samples=10)
    changes = [detector.update(1, 0.2, (5, 5)) for _ in range(12)]

    assert changes.count(FlowChange.ENTERED) == 1 and detector.focused
    assert detector.update(2, 1.0, (9, 9)) is None  # looking something up is fine
    assert detector.update(2, 16.0, (9, 9)) is FlowChange.LEFT


def test_mousing_about_or_long_gaps_are_not_focus() -> None:
    wandering = FlowDetector(samples=10)
    assert not any(wandering.update(1, 0.1, (n, n)) for n in range(40))
    broken = FlowDetector(samples=10)
    idles = ([0.1] * 8 + [20.0]) * 4
    assert not any(broken.update(1, idle, (1, 1)) for idle in idles)
