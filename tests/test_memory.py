import asyncio
import os
from datetime import datetime, timedelta
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox

from cherry.core.tools import ModelTurn
from cherry.desktop.fake import FakeDesktop
from cherry.runtime.memory import (
    HISTORY_LIMIT,
    ConversationMemory,
    Exchange,
    PersistentMemory,
    TaskStatus,
)
from cherry.runtime.pipeline import TurnPipeline
from cherry.ui.memory_dialog import MemoryDialog


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 28, 21, 40)

    def __call__(self) -> datetime:
        return self.now


def turn(memory: ConversationMemory, request: str, reply: str = "ok", done: bool = False):
    memory.begin_turn(request)
    if done:
        memory.task.status = TaskStatus.DONE
    memory.remember(Exchange(request, reply))


def test_a_new_process_recalls_yesterday(tmp_path: Path) -> None:
    clock = Clock()
    path = tmp_path / "memory.json"
    first = PersistentMemory(path, clock=clock)
    turn(first, "Export my reel", "Open Deliver.", done=True)
    first.add_note("Edits at 1080 by 1920")

    clock.now += timedelta(days=1)
    second = PersistentMemory(path, clock=clock)
    second.begin_turn("What were we doing?")
    recalled = second.recall()

    assert "Edits at 1080 by 1920" in recalled
    assert "yesterday 21:40: Export my reel (done)" in recalled
    assert second.history() == (("[yesterday 21:40] Export my reel", "Open Deliver."),)


def test_consent_is_never_saved(tmp_path: Path) -> None:
    path = tmp_path / "memory.json"
    first = PersistentMemory(path)
    first.begin_turn("Make a folder").screen_consent = True
    first.remember(Exchange("Make a folder", "Done."))

    assert "screen_consent" not in path.read_text(encoding="utf-8")
    assert PersistentMemory(path).task.screen_consent is None


def test_an_old_task_resumes_only_when_the_user_picks_it_up(tmp_path: Path) -> None:
    clock = Clock()
    path = tmp_path / "memory.json"
    turn(PersistentMemory(path, clock=clock), "Colour grade the clip")
    clock.now += timedelta(hours=7)

    assert PersistentMemory(path, clock=clock).begin_turn("continue").goal == (
        "Colour grade the clip"
    )
    resumed = PersistentMemory(path, clock=clock)
    assert resumed.begin_turn("How do I zip a file?").goal == "How do I zip a file?"
    assert "Colour grade the clip" in resumed.recall()


def test_new_task_keeps_notes_and_journal_but_forget_removes_all(tmp_path: Path) -> None:
    path = tmp_path / "memory.json"
    memory = PersistentMemory(path)
    turn(memory, "First")
    memory.add_note("Likes shortcuts")

    memory.clear()
    reloaded = PersistentMemory(path)
    assert reloaded.task is None and reloaded.history() == ()
    assert reloaded.notes == ["Likes shortcuts"] and len(reloaded.journal) == 1

    reloaded.forget_everything()
    empty = PersistentMemory(path)
    assert empty.notes == [] and empty.journal == []
    assert "Likes shortcuts" not in path.read_text(encoding="utf-8")


def test_history_stays_bounded_and_notes_are_not_duplicated(tmp_path: Path) -> None:
    memory = PersistentMemory(tmp_path / "memory.json")
    for number in range(HISTORY_LIMIT + 5):
        turn(memory, f"request {number}")
    memory.add_note("same")
    memory.add_note("  same ")

    assert len(PersistentMemory(memory.path).history()) == HISTORY_LIMIT
    assert memory.notes == ["same"]


def test_a_damaged_file_is_set_aside_not_fatal(tmp_path: Path) -> None:
    path = tmp_path / "memory.json"
    path.write_text("{not json", encoding="utf-8")

    memory = PersistentMemory(path)

    assert memory.history() == ()
    assert (tmp_path / "memory.unreadable.json").exists()


def _ask(memory: ConversationMemory, request: str):
    class Model:
        async def start(self, _system, user_prompt, *_rest):
            self.prompt = user_prompt
            return ModelTurn(text="Noted. [REMEMBER:Prefers dark mode] [POINT:none]")

    return asyncio.run(TurnPipeline(Model, FakeDesktop(), memory).run(request))


def test_a_note_is_saved_when_the_user_asks_and_shown_to_them() -> None:
    memory = ConversationMemory()

    result = _ask(memory, "Remember that I prefer dark mode")

    assert memory.notes == ["Prefers dark mode"]
    assert "Saved to memory: Prefers dark mode" in result.text
    assert "REMEMBER" not in result.text


def test_a_note_the_user_did_not_ask_for_is_discarded() -> None:
    memory = ConversationMemory()

    result = _ask(memory, "What does this page say?")

    assert memory.notes == []
    assert "Saved to memory" not in result.text


def test_memory_dialog_lists_and_forgets(tmp_path: Path, monkeypatch) -> None:
    app = QApplication.instance() or QApplication([])
    memory = PersistentMemory(tmp_path / "memory.json")
    turn(memory, "A task")
    memory.add_note("A note")
    dialog = MemoryDialog(memory)
    app.processEvents()

    assert dialog.notes_list.count() == 1 and dialog.tasks_list.count() == 1

    monkeypatch.setattr(
        QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes
    )
    dialog._forget_everything()

    assert dialog.notes_list.count() == 0 and memory.journal == []
