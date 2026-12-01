import asyncio
import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from cherry.core.models import ToolRisk
from cherry.core.tools import ModelTurn, ToolCall
from cherry.desktop.fake import FakeDesktop
from cherry.files.access import SharedFolders
from cherry.files.tools import FileToolExecutor, file_tool_definitions
from cherry.runtime.memory import ConversationMemory
from cherry.runtime.pipeline import ToolSet, TurnPipeline
from cherry.ui.files_tab import FilesTab


@pytest.fixture
def tree(tmp_path: Path) -> SharedFolders:
    root = tmp_path / "shared"
    (root / "college" / "os").mkdir(parents=True)
    (root / "college" / "os" / "budget-notes.txt").write_text(
        "Fees\nTotal: 4200 rupees\n", encoding="utf-8"
    )
    (root / "code.py").write_text("class Reel:\n    def export(self):\n        pass\n", "utf-8")
    (root / ".env").write_text("API_KEY=abc Total", encoding="utf-8")
    (root / "passwords.txt").write_text("Total secret", encoding="utf-8")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "budget.txt").write_text("Total", encoding="utf-8")
    (root / "photo.bin").write_bytes(b"\0\1\2Total")
    (tmp_path / "private.txt").write_text("outside", encoding="utf-8")
    folders = SharedFolders()
    folders.add(root)
    return folders


def names(output: str) -> list[str]:
    return [Path(match["path"]).name for match in json.loads(output)["matches"]]


def test_finds_files_in_deep_folders_by_name_and_by_content(tree: SharedFolders) -> None:
    assert names(tree.find("budget")) == ["budget-notes.txt"]
    found = json.loads(tree.find(containing="total"))["matches"]
    assert [Path(item["path"]).name for item in found] == ["budget-notes.txt"]
    assert found[0]["matching_line"] == "2: Total: 4200 rupees"


def test_secrets_and_outsiders_cannot_be_read(tree: SharedFolders) -> None:
    root = tree.folders[0]
    for path in (
        root / ".env",
        root / "passwords.txt",
        root.parent / "private.txt",
        root / ".." / "private.txt",
        Path("relative.txt"),
    ):
        with pytest.raises(ValueError):
            tree.read(str(path))
    listed = json.loads(tree.listing(str(root)))["items"]
    assert ".env" not in listed and "passwords.txt" not in listed


def test_reading_listing_and_outlining(tree: SharedFolders) -> None:
    root = tree.folders[0]

    assert "4200" in tree.read(str(root / "college" / "os" / "budget-notes.txt"))
    assert "def export  (line 2)" in tree.outline(str(root / "code.py"))
    assert "college\\" in json.loads(tree.listing(str(root)))["items"]
    with pytest.raises(ValueError, match="not a plain text file"):
        tree.read(str(root / "photo.bin"))


def test_nothing_is_offered_until_a_folder_is_shared(tmp_path: Path) -> None:
    store = tmp_path / "folders.json"
    folders = SharedFolders(store)
    assert file_tool_definitions(folders) == []
    with pytest.raises(ValueError, match="whole drive"):
        folders.add(Path(tmp_path.anchor))

    folders.add(tmp_path)

    tools = file_tool_definitions(SharedFolders(store))
    assert {tool.name for tool in tools} >= {"files_find", "files_read"}
    assert all(
        tool.risk is ToolRisk.READ for tool in tools if tool.name != "files_show"
    )


def test_the_pipeline_searches_without_touching_the_screen(tree: SharedFolders) -> None:
    class Model:
        def __init__(self) -> None:
            self.results = []

        async def start(self, *_args):
            return ModelTurn(
                tool_calls=(ToolCall("1", "files_find", {"name": "budget"}),)
            )

        async def continue_with_results(self, results, *_args):
            self.results.extend(results)
            return ModelTurn(text="Found it.")

    async def tools(_application: str) -> ToolSet:
        return ToolSet(tuple(file_tool_definitions(tree)))

    model = Model()
    desktop = FakeDesktop()
    pipeline = TurnPipeline(
        lambda: model,
        desktop,
        ConversationMemory(),
        tool_provider=tools,
        tool_executor=FileToolExecutor(tree),
    )

    asyncio.run(pipeline.run("Where are my budget notes?"))

    assert "budget-notes.txt" in model.results[0].output
    assert desktop.actions == []


def test_files_tab_adds_and_lists(tmp_path: Path) -> None:
    app = QApplication.instance() or QApplication([])
    folders = SharedFolders()
    tab = FilesTab(folders)

    tab.add(tmp_path)
    app.processEvents()

    assert tab.list.count() == 1
