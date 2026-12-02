import json
import urllib.error
import urllib.request

from cherry.core.board import BoardKind, parse_board
from cherry.scene.viewer import THREE, SceneViewer
from cherry.ui.whiteboard import arrange

SOURCE = json.dumps(
    {
        "kind": "scene",
        "title": "Hydrogen atom",
        "solids": [
            {"id": "n", "shape": "sphere", "label": "Proton", "size": [0.8, 0.8, 0.8]},
            {"id": "e", "shape": "sphere", "position": [3, 0, 0], "color": "#3987e5",
             "label": "Electron", "detail": "orbits the nucleus", "spin": True},
            {"id": "x", "shape": "hexagon"},
            {"id": "far", "shape": "box", "position": [999, 0, "bad"], "size": [50, -1, 2]},
        ],
        "edges": [{"from": "n", "to": "e", "label": "pull"}, {"from": "n", "to": "ghost"}],
    }
)


def fetch(url: str, host: str | None = None) -> tuple[int, bytes]:
    request = urllib.request.Request(url, headers={"Host": host} if host else {})
    try:
        with urllib.request.urlopen(request, timeout=5) as reply:
            return reply.status, reply.read()
    except urllib.error.HTTPError as error:
        return error.code, b""


def test_a_scene_is_read_and_made_safe() -> None:
    board = parse_board(SOURCE)

    assert board and board.kind is BoardKind.SCENE
    assert [solid.id for solid in board.solids] == ["n", "e", "far"]  # the hexagon is dropped
    electron = board.solids[1]
    assert electron.colour == "#3987e5" and electron.spin and electron.position == (3, 0, 0)
    far = board.solids[2]
    assert far.position == (0.0, 0.0, 0.0)  # an unreadable position falls back
    assert far.size == (10.0, 0.05, 2.0)  # sizes are kept in range
    assert [edge.target for edge in board.edges] == ["e"]  # links to nothing are dropped
    assert "Proton" in board.summary()


def test_a_scene_without_shapes_is_refused() -> None:
    assert parse_board('{"kind":"scene","title":"x","solids":[{"shape":"star"}]}') is None
    assert parse_board('{"kind":"scene","title":"x"}') is None


def test_the_card_lists_every_part() -> None:
    board = parse_board(SOURCE)
    items, height = arrange(board, 500)

    assert len(items) == len(board.solids) + 1 and height > 0


def test_three_is_bundled_and_the_viewer_serves_the_scene_locally() -> None:
    assert THREE.is_file() and THREE.stat().st_size > 100_000
    viewer = SceneViewer()
    link = viewer.present(parse_board(SOURCE))
    try:
        assert b"CHERRY 3D" in fetch(link)[1]
        assert b"THREE" in fetch(f"{link}three.min.js")[1]
        first = json.loads(fetch(f"{link}scene.json")[1])
        assert first["title"] == "Hydrogen atom" and len(first["solids"]) == 3
        viewer.present(parse_board('{"kind":"scene","title":"Next","solids":[{"shape":"cone"}]}'))
        second = json.loads(fetch(f"{link}scene.json")[1])
        assert second["version"] == first["version"] + 1 and second["title"] == "Next"
        assert fetch(f"{link}scene.json", host="attacker.example")[0] == 403
        assert fetch(f"{link}other")[0] == 404
    finally:
        viewer.stop()
