"""The reel editor as a tool CHERRY's model can call, limited to shared folders."""

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any

from cherry.core.models import ToolRisk
from cherry.core.tools import ToolDefinition
from cherry.files.access import SharedFolders
from cherry.reel.davinci import SCRIPT_NAME, SIZES, Job, prepare
from cherry.reel.media import AUDIO_TYPES, PHOTO_TYPES, VIDEO_TYPES
from cherry.reel.plan import GRADES

SOURCE = "reel"
OUTPUT_FOLDER = "cherry-edits"


def reel_tool_definitions(folders: SharedFolders) -> list[ToolDefinition]:
    """Offered only when a folder is shared, since the clips must come from one."""

    if not folders.folders:
        return []
    properties = {
        "clips": {
            "type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 30,
            "description": "Full paths of videos or pictures, in the order to use them.",
        },
        "music": {"type": "string", "description": "Full path of the track to cut to. "
                  "Omit to use the first clip's sound."},
        "text": {"type": "string", "description": 'The user\'s on-screen phrases split by "|". '
                 "A phrase may start with a look: word, punch, question, giant, stack, type, "
                 "hollow. Use only words the user gave; never write song lyrics."},
        "handle": {"type": "string", "description": "Name for the end card, if the user "
                   "wants one."},
        "grade": {"type": "string", "enum": list(GRADES)},
        "shape": {"type": "string", "enum": list(SIZES)},
        "seconds": {"type": "number", "minimum": 3, "maximum": 90},
    }
    return [
        ToolDefinition(
            "reel_edit",
            "Edit the user's clips into a beat-synced reel in DaVinci Resolve: cuts on audio "
            "spikes, colour-page grade, Fusion typography, hollow flashing letters, light rays "
            "and flashes, then render. Use when the user says they shot or recorded a video "
            "and wants it edited like that. Find the files with files_find; ask for the "
            "on-screen words if none were given. It prepares a script that you or the user "
            "starts inside Resolve. Originals are never changed.",
            {"type": "object", "properties": properties, "required": ["clips"],
             "additionalProperties": False},
            # Creates a file and takes a while, so the user approves each run.
            ToolRisk.EXTERNAL,
            SOURCE,
        )
    ]


class ReelToolExecutor:
    def __init__(
        self,
        folders: SharedFolders,
        progress: Callable[[str], None] = lambda _message: None,
        run: Callable[..., Any] = prepare,
    ) -> None:
        self.folders = folders
        self.progress = progress
        self.run = run

    def _input(self, text: str, kinds: set[str]) -> Path:
        path = self.folders.resolve(text)  # refuses anything outside the shared folders
        if path.suffix.casefold() not in kinds or not path.is_file():
            raise ValueError(f"{path.name} is not a usable media file.")
        return path

    def job(self, arguments: dict[str, Any]) -> Job:
        clips = tuple(
            self._input(str(item), VIDEO_TYPES | PHOTO_TYPES) for item in arguments["clips"]
        )
        music = arguments.get("music")
        return Job(
            clips,
            clips[0].parent / OUTPUT_FOLDER,
            self._input(str(music), AUDIO_TYPES | VIDEO_TYPES) if music else None,
            str(arguments.get("text", ""))[:600],
            str(arguments.get("handle", ""))[:40],
            str(arguments.get("grade") or "bright-film"),
            str(arguments.get("shape") or ""),
            float(arguments.get("seconds") or 15),
        )

    async def execute(self, tool: ToolDefinition, arguments: dict[str, Any]) -> str:
        job = self.job(arguments)
        ready = await asyncio.to_thread(self.run, job, self.progress)
        return (
            f"The edit is ready for DaVinci Resolve: {len(ready.plan.segments)} shots on "
            f"{len(ready.plan.beats)} audio spikes. It is NOT built yet. With DaVinci Resolve "
            f"open, the menu Workspace > Scripts > {SCRIPT_NAME} builds it in a new project "
            f"and renders to {job.output_folder}. Open that menu with the desktop tools if "
            "the user allows it, otherwise tell them to click it."
        )
