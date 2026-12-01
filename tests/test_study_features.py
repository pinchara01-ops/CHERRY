import asyncio
import json
import urllib.error
import urllib.request
from datetime import datetime, timedelta

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from cherry.core.board import parse_board
from cherry.core.models import ScreenPermission
from cherry.core.observation import Rect, UiElement
from cherry.core.shapes import Shape, ShapeKind
from cherry.desktop.fake import FakeDesktop, fake_observation
from cherry.providers.client import ModelTurn, ToolCall
from cherry.runtime import desktop_tools, skills
from cherry.runtime.memory import ConversationMemory
from cherry.runtime.notes import Notebook, user_asked_for_note
from cherry.runtime.pipeline import TurnPipeline
from cherry.runtime.reply import parse_reply
from cherry.sharing.render import board_picture, screen_picture
from cherry.sharing.room import StudyRoom
from cherry.ui.movable import Mover, Positions
from cherry.ui.sticky import StickyBoard
from cherry.ui.stop_button import StopButton
from cherry.ui.whiteboard import Whiteboard

BOARD = '{"kind":"flow","title":"T","nodes":[{"id":"a","label":"A"}],"edges":[]}'


def application() -> QApplication:
    return QApplication.instance() or QApplication([])


def drag(widget, by: QPoint) -> None:
    start = QPoint(5, 5)
    QTest.mousePress(widget, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(widget, start + by)
    QTest.mouseRelease(widget, Qt.MouseButton.LeftButton, pos=start)


# --- movable boxes ---


def test_a_dragged_box_stays_where_it_was_put(tmp_path) -> None:
    application()
    positions = Positions(tmp_path / "positions.json")
    board = Whiteboard(positions)
    area = QRect(0, 0, 700, 700)
    board.present(parse_board(BOARD), "Text", area, on_left=True)
    before = board.pos()

    drag(board, QPoint(60, 25))

    assert board.pos() != before
    assert Positions(tmp_path / "positions.json").get("whiteboard") == board.pos()
    board.hide()


def test_dragging_the_stop_button_does_not_press_it() -> None:
    application()
    button = StopButton(Positions())
    pressed = []
    button.clicked.connect(lambda: pressed.append(True))
    button.summon()

    drag(button, QPoint(-50, -50))
    assert pressed == [] and button.mover.chosen is not None
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    assert pressed == [True]
    button.hide()


def test_the_whiteboard_folds_to_its_title() -> None:
    application()
    board = Whiteboard()
    board.present(parse_board(BOARD), "Text", QRect(0, 0, 900, 700), on_left=False)
    full = board.height()

    board.fold_button.click()
    assert board.height() < 100 and not board.scroll.isVisible()
    board.fold_button.click()
    assert board.height() == full
    board.hide()


def test_unmoved_boxes_report_no_choice() -> None:
    application()
    assert Mover(Whiteboard(), "x").restore() is False


# --- sticky notes and reminders ---


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 1, 1, 9, 0)

    def __call__(self) -> datetime:
        return self.now


def test_reminders_ring_once_and_notes_survive_a_restart(tmp_path) -> None:
    clock = Clock()
    book = Notebook(tmp_path / "notes.json", clock)
    book.add("Revise graphs", minutes=10)
    book.add("Just a note")

    assert book.take_due() == []
    clock.now += timedelta(minutes=11)
    assert [note.text for note in book.take_due()] == ["Revise graphs"]
    assert book.take_due() == []
    assert len(Notebook(tmp_path / "notes.json").notes) == 2


def test_note_tags_are_read_and_need_the_users_own_words() -> None:
    reply = parse_reply("Sure. [REMIND:25:Take a break] [STICKY:Formula: F=ma] [POINT:none]")

    assert reply.stickies == (("Take a break", 25.0), ("Formula: F=ma", None))
    assert reply.text == "Sure."
    assert user_asked_for_note("remind me in 25 minutes")
    assert not user_asked_for_note("what is on this page?")


def test_a_sticky_note_can_be_typed_in_moved_and_deleted(tmp_path) -> None:
    application()
    book = Notebook(tmp_path / "notes.json")
    board = StickyBoard(book)
    widget = board.add("Hello")
    widget.editor.setPlainText("Changed")
    widget.move(120, 130)
    application().processEvents()

    saved = Notebook(tmp_path / "notes.json").notes[0]
    assert (saved.text, saved.x, saved.y) == ("Changed", 120, 130)
    widget.delete()
    assert book.notes == []


# --- looking at other windows ---


class Session:
    def __init__(self, *turns: ModelTurn) -> None:
        self.turns = list(turns)
        self.references: tuple = ()

    async def start(self, *_arguments) -> ModelTurn:
        return self.turns.pop(0)

    async def continue_with_results(self, results, _tools, _follow_up, _image, references=()):
        self.results = results
        self.references = tuple(references)
        return self.turns.pop(0)


def look_turn() -> ModelTurn:
    call = ToolCall("1", desktop_tools.LOOK, {"window_handle": 200})
    return ModelTurn("", (call,))


def run_look(approve: bool):
    desktop = FakeDesktop()
    session = Session(look_turn(), ModelTurn("Compared. [POINT:none]", ()))
    asked = []

    def consent(request):
        asked.append(request)
        return approve

    pipeline = TurnPipeline(
        lambda: session, desktop, ConversationMemory(), consent=consent,
        screen_permission=ScreenPermission.ASK,
    )
    asyncio.run(pipeline.run("compare with my notes window"))
    return desktop, session, asked


def test_another_window_is_seen_only_after_a_yes() -> None:
    desktop, session, asked = run_look(approve=True)

    assert len(asked) == 1
    assert ("look", 200) in desktop.actions
    assert len(session.references) == 1
    assert "OTHER WINDOW" in session.results[0].output


def test_a_refused_look_sends_nothing() -> None:
    desktop, session, _asked = run_look(approve=False)

    assert desktop.actions == [] and session.references == ()
    assert session.results[0].is_error


# --- skills ---


def screen(*names: str):
    elements = tuple(
        UiElement(f"e{index}", "Button", name, Rect(110, 60 + 40 * index, 200, 90 + 40 * index))
        for index, name in enumerate(names, 1)
    )
    return fake_observation(elements=elements)


def flow(text: str) -> skills.Run:
    return skills.Run(
        "log my hours",
        "test.exe",
        [
            skills.Step("desktop_click", role="Button", name="New"),
            skills.Step("desktop_type_text", text=text),
        ],
    )


def test_a_flow_is_offered_after_three_runs_and_asks_for_changing_text(tmp_path) -> None:
    book = skills.SkillBook(tmp_path / "skills.json")

    assert book.record(flow("a")) is None
    assert book.record(flow("b")) is None
    draft = book.record(flow("c"))

    assert draft and draft.steps[1].ask_text and draft.steps[1].text == ""
    book.add(draft)
    assert book.record(flow("d")) is None  # already saved
    reloaded = skills.SkillBook(tmp_path / "skills.json")
    assert reloaded.named("run log my hours") and not reloaded.named("log something else")


def test_a_refused_offer_is_not_repeated() -> None:
    book = skills.SkillBook()
    for _ in range(2):
        book.record(flow("same"))
    book.refuse(book.record(flow("same")))

    assert book.record(flow("same")) is None


def test_the_pipeline_reports_a_repeatable_flow() -> None:
    desktop = FakeDesktop([screen("New")])
    click = ToolCall("1", "desktop_click", {"element_id": "e1"})
    keys = ToolCall("2", "desktop_press_keys", {"keys": ["tab"]})
    session = Session(
        ModelTurn("", (click,)),
        ModelTurn("", (keys,)),
        ModelTurn("Done. [TASK:done] [POINT:none]", ()),
    )
    pipeline = TurnPipeline(
        lambda: session, desktop, ConversationMemory(), consent=lambda _r: True,
    )
    result = asyncio.run(pipeline.run("add an entry"))

    assert [step.tool for step in result.flow.steps] == ["desktop_click", "desktop_press_keys"]
    assert result.flow.steps[0].name == "New"


def test_replay_clicks_by_name_wherever_the_control_moved() -> None:
    desktop = FakeDesktop([screen("Other", "New")])
    skill = skills.Skill("s", "test.exe", flow("x").steps)

    done = skills.replay(skill, desktop, {}, confirm=lambda *_: False)

    assert done == 2
    clicks = [action for action in desktop.actions if action[0] == "click"]
    assert clicks[0][1:3] == (155, 155) and ("type", "x") in desktop.actions


def test_replay_still_asks_before_deleting_and_stops_on_no() -> None:
    desktop = FakeDesktop([screen("Delete")])
    skill = skills.Skill(
        "s", "test.exe", [skills.Step("desktop_click", role="Button", name="Delete")]
    )
    asked = []

    try:
        skills.replay(skill, desktop, {}, confirm=lambda *a: asked.append(a) or False)
    except skills.SkillStopped:
        pass

    assert asked and desktop.actions == []


def test_replay_refuses_the_wrong_application() -> None:
    desktop = FakeDesktop([screen("New")])
    skill = skills.Skill("s", "excel.exe", flow("x").steps)

    try:
        skills.replay(skill, desktop, {}, confirm=lambda *_: True)
        raise AssertionError("should have stopped")
    except skills.SkillStopped as reason:
        assert "excel.exe" in str(reason)
    assert desktop.actions == []


# --- study room ---


def get(url: str):
    with urllib.request.urlopen(url, timeout=5) as response:
        return response.status, response.read()


def status_of(url: str, data: bytes | None = None) -> int:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=5) as reply:
            return reply.status
    except urllib.error.HTTPError as error:
        return error.code


def test_the_room_serves_drawings_only_to_holders_of_the_link() -> None:
    pings = []
    room = StudyRoom(lambda x, y: pings.append((x, y)))
    room.publish(caption="ignored while closed")
    link = room.start(host="127.0.0.1")
    try:
        assert b"CHERRY study room" in get(link)[1]
        room.publish(caption="Hello", board="abc")
        state = json.loads(get(f"{link}/state")[1])
        assert (state["caption"], state["board"], state["screen"]) == ("Hello", "abc", None)

        base = link.rsplit("/", 1)[0]
        assert status_of(f"{base}/wrong-token/state") == 404
        assert status_of(link.split("/room/")[0] + "/") == 404

        assert status_of(f"{link}/point", b'{"x":0.5,"y":0.25}') == 204
        assert status_of(f"{link}/point", b'{"x":"no"}') == 400
        assert status_of(f"{link}/point", b"x" * 500) == 404
        assert pings == [(0.5, 0.25)]
    finally:
        room.stop()
    try:
        get(link)
        raise AssertionError("the room should be closed")
    except urllib.error.URLError:
        pass


def test_pictures_for_the_room_are_made() -> None:
    application()
    from PySide6.QtGui import QColor, QImage

    from cherry.sharing.render import encode

    image = QImage(400, 300, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    url = f"data:image/png;base64,{encode(image)}"
    area = Rect(0, 0, 800, 600)
    shape = Shape(ShapeKind.BOX, "Here", Rect(100, 100, 300, 200))

    assert board_picture(parse_board(BOARD))
    marked = screen_picture(url, area, (shape,), (400, 300, "Click"))
    assert marked and marked != encode(image)
    assert screen_picture("data:image/png;base64,zz", area, ()) is None


# --- the whole window ---


class NoSecrets:
    def get_password(self, *_):
        return None

    def set_password(self, *_):
        pass

    def delete_password(self, *_):
        pass


def test_one_answer_makes_notes_shares_drawings_and_offers_a_skill(tmp_path) -> None:
    from cherry.integrations.registry import McpRegistry
    from cherry.providers.registry import ProviderRegistry
    from cherry.runtime.pipeline import TurnResult
    from cherry.ui.main_window import CherryMainWindow

    application()
    window = CherryMainWindow(
        McpRegistry(tmp_path / "mcp.json", NoSecrets()),
        ProviderRegistry(tmp_path / "providers.json", NoSecrets()),
    )
    for timer in (
        window.active_window_timer,
        window.talk_timer,
        window.point_timer,
        window.stuck_timer,
    ):
        timer.stop()
    window.room.start(host="127.0.0.1")
    try:
        for text in ("a", "b", "c"):
            window._agent_finished(
                TurnResult(
                    "Here you go.",
                    board=parse_board(BOARD),
                    stickies=(("Revise", 5.0),) if text == "c" else (),
                    flow=flow(text),
                )
            )
        state = json.loads(window.room._snapshot())

        assert state["board"] and state["caption"] == "Here you go."
        assert state["screen"] is None
        assert [note.text for note in window.notes.notebook.notes] == ["Revise"]
        assert window.skill_offer.isVisible() and window._skill_draft
        assert window.skill_book.named("run log my hours") is None  # not saved yet
    finally:
        window.close_study_room()
        window.notes.hide_all()
        window.skill_offer.hide()
        window.whiteboard.hide()
        window.instructions.hide()
        window.hide()
    assert not window.room.open
