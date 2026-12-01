"""The file tools offered to the model, and the executor that runs them."""

import asyncio
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

from cherry.core.models import ToolRisk
from cherry.core.tools import ToolDefinition
from cherry.files.access import SharedFolders

SOURCE = "files"


def _tool(
    name: str, description: str, properties: dict, required: list[str], risk=ToolRisk.READ
) -> ToolDefinition:
    schema = {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }
    return ToolDefinition(name, description, schema, risk, SOURCE, trusted=True)


def file_tool_definitions(folders: SharedFolders) -> list[ToolDefinition]:
    """No shared folder means no file tools at all."""

    if not folders.folders:
        return []
    shared = ", ".join(str(folder) for folder in folders.folders)[:600]
    path = {"type": "string", "description": "Full path."}
    return [
        _tool(
            "files_find",
            "Search all shared folders and their subfolders without clicking. Match words in "
            f"the name, text inside text files, or both. Shared: {shared}",
            {"name": {"type": "string"}, "containing": {"type": "string"}},
            [],
        ),
        _tool(
            "files_list",
            "List one folder. Without a path, lists the shared folders.",
            {"path": path},
            [],
        ),
        _tool(
            "files_read", "Read the start of a plain text or code file.", {"path": path}, ["path"]
        ),
        _tool(
            "files_outline",
            "Classes and functions in a Python file, from its syntax tree.",
            {"path": path},
            ["path"],
        ),
        _tool(
            "files_show",
            "Open File Explorer at a file or folder so the user can see it. Does not open files.",
            {"path": path},
            ["path"],
            ToolRisk.WRITE,
        ),
    ]


def show_in_explorer(path: Path) -> None:
    if path.is_dir():
        subprocess.Popen(["explorer.exe", str(path)])
    else:
        # Selects the file; it is never launched.
        subprocess.Popen(f'explorer.exe /select,"{path}"')


class FileToolExecutor:
    def __init__(
        self, folders: SharedFolders, show: Callable[[Path], None] = show_in_explorer
    ) -> None:
        self.folders = folders
        self.show = show

    async def execute(self, tool: ToolDefinition, arguments: dict[str, Any]) -> str:
        path = str(arguments.get("path", ""))
        if tool.name == "files_find":
            return await asyncio.to_thread(
                self.folders.find,
                str(arguments.get("name", "")),
                str(arguments.get("containing", "")),
            )
        if tool.name == "files_list":
            return await asyncio.to_thread(self.folders.listing, path)
        if tool.name == "files_read":
            return await asyncio.to_thread(self.folders.read, path)
        if tool.name == "files_outline":
            return await asyncio.to_thread(self.folders.outline, path)
        if tool.name == "files_show":
            target = self.folders.resolve(path)
            if not target.exists():
                raise ValueError("That path does not exist.")
            self.show(target)
            return "Opened File Explorer there."
        raise ValueError(f"Unknown file tool: {tool.name}")
