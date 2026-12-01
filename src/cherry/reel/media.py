"""Talking to FFmpeg."""

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

VIDEO_TYPES = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}
PHOTO_TYPES = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
AUDIO_TYPES = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class MediaError(RuntimeError):
    pass


def tool(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise MediaError(
            f"{name} was not found. Install FFmpeg (winget install Gyan.FFmpeg), then "
            "restart CHERRY."
        )
    return found


@dataclass(frozen=True)
class Media:
    path: Path
    seconds: float
    width: int
    height: int
    has_video: bool
    has_audio: bool

    @property
    def is_photo(self) -> bool:
        return self.path.suffix.casefold() in PHOTO_TYPES


def probe(path: Path) -> Media:
    if not path.is_file():
        raise MediaError(f"{path.name} does not exist.")
    result = subprocess.run(
        [tool("ffprobe"), "-v", "error", "-of", "json", "-show_entries",
         "format=duration:stream=codec_type,width,height", str(path)],
        capture_output=True, encoding="utf-8", errors="replace", creationflags=HIDDEN,
        check=False,
    )
    if result.returncode:
        raise MediaError(f"{path.name} could not be read as video, picture or sound.")
    data = json.loads(result.stdout or "{}")
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    try:
        seconds = float(data.get("format", {}).get("duration", 0))
    except ValueError:
        seconds = 0.0
    return Media(
        path,
        seconds,
        int(video.get("width", 0)) if video else 0,
        int(video.get("height", 0)) if video else 0,
        video is not None,
        any(s.get("codec_type") == "audio" for s in streams),
    )
