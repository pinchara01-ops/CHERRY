"""The reel editor as a tool CHERRY's model can call, limited to shared folders."""

import asyncio
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from cherry.core.models import ToolRisk
from cherry.core.tools import ToolDefinition
from cherry.files.access import SharedFolders
from cherry.reel.media import AUDIO_TYPES, PHOTO_TYPES, VIDEO_TYPES
from cherry.reel.plan import GRADES
from cherry.reel.render import SIZES, Job, render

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
            "Edit the user's clips into a beat-synced reel: cuts on audio spikes, colour "
            "grade, kinetic typography, hollow flashing letters, light rays and flashes. Use "
            "when the user says they shot or recorded a video and wants it edited like that. "
            "Find the files with files_find; ask for the on-screen words if none were given. "
            "Writes a new video and never changes the originals.",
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
        run: Callable[..., Any] = render,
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
        folder = clips[0].parent / OUTPUT_FOLDER
        number = 1
        while (output := folder / f"{clips[0].stem[:40]}-edit-{number}.mp4").exists():
            number += 1
        return Job(
            clips,
            output,
            self._input(str(music), AUDIO_TYPES | VIDEO_TYPES) if music else None,
            str(arguments.get("text", ""))[:600],
            str(arguments.get("handle", ""))[:40],
            str(arguments.get("grade") or "bright-film"),
            str(arguments.get("shape") or ""),
            float(arguments.get("seconds") or 15),
        )

    async def execute(self, tool: ToolDefinition, arguments: dict[str, Any]) -> str:
        job = self.job(arguments)
        cancelled = threading.Event()
        try:
            plan = await asyncio.to_thread(self.run, job, self.progress, cancelled)
        except asyncio.CancelledError:
            cancelled.set()  # stops FFmpeg when the user presses Stop
            raise
        return (
            f"Edited video saved to {job.output}. {len(plan.segments)} shots cut on "
            f"{len(plan.beats)} audio spikes, {len(plan.captions)} text moments. Offer to "
            "show it with files_show."
        )
