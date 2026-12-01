"""Prepare an edit and hand it to DaVinci Resolve as a script in its Scripts menu.

CHERRY listens to the track and decides the cuts; Resolve builds the timeline,
grades on the colour page, animates type and accents in Fusion, and renders.
The free edition only runs scripts started from inside Resolve, so one menu click
(Workspace > Scripts > CHERRY Reel) starts it.
"""

import math
import os
import struct
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from cherry.reel.beats import onsets, samples
from cherry.reel.media import Media, MediaError, probe
from cherry.reel.plan import GRADES, Plan, Segment, make_plan
from cherry.reel.typography import Phrase, parse_phrases, two_lines

FPS = 30
SIZES = {"vertical": (1080, 1920), "wide": (1920, 1080), "square": (1080, 1080),
         "classic": (1440, 1080)}
MAXIMUM_SECONDS = 90
MAXIMUM_CLIPS = 30
SCRIPT_NAME = "CHERRY Reel"
RAYS_WIDTH = 270
RUNTIME = Path(__file__).with_name("davinci.lua")

WHITE, RED, VIOLET, BLUE = "F4F1EA", "D7102A", "2E16D8", "2A18D0"
LIME, MINT, INK, ORANGE = "C8F02B", "3BF08F", "1D1D1F", "F0531C"


@dataclass(frozen=True)
class Job:
    clips: tuple[Path, ...]
    output_folder: Path
    music: Path | None = None
    text: str = ""
    handle: str = ""
    grade: str = "bright-film"
    shape: str = ""
    seconds: float = 15.0
    render: bool = True


def resolve_folder(environment: dict | None = None) -> Path:
    environment = os.environ if environment is None else environment
    base = environment.get("APPDATA")
    if not base:
        raise MediaError("DaVinci Resolve scripting is only supported on Windows here.")
    return Path(base) / "Blackmagic Design" / "DaVinci Resolve" / "Support"


def ray_png(width: int, height: int) -> bytes:
    """Warm light rays from the upper right, on black, for a screen blend."""

    sx, sy = width * 0.82, height * 0.08
    reach = math.hypot(width, height)
    rows = bytearray()
    for y in range(height):
        rows.append(0)  # no PNG row filter
        for x in range(width):
            dx, dy = x - sx, y - sy
            far = math.hypot(dx, dy) / reach
            angle = math.atan2(dy, dx)
            beam = max(0.0, math.sin(angle * 17)) ** 3 + 0.6 * max(
                0.0, math.sin(angle * 29 + 1.3)) ** 4
            level = min(1.0, math.exp(-far * 7) * 1.4 + beam * math.exp(-far * 1.7) * 0.75)
            rows += bytes((int(255 * level), int(205 * level), int(135 * level)))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + chunk(b"IEND", b""))


def cdl(grade: str, accent: str) -> dict[str, str]:
    """The colour-page values for one shot: the style's grade, then its accent."""

    values = dict(GRADES[grade])
    if accent == "mono":
        values.update(saturation="0", power="1.18 1.18 1.18", slope="1.08 1.08 1.08")
    elif accent == "duotone":
        values.update(saturation="0.12", slope="1.35 0.62 0.68", offset="0.14 -0.02 0.01")
    elif accent == "black":
        values.update(slope="0 0 0", offset="0 0 0", saturation="0")
    return values


def _rgb(colour: str) -> dict[str, float]:
    return {
        "red": round(int(colour[0:2], 16) / 255, 4),
        "green": round(int(colour[2:4], 16) / 255, 4),
        "blue": round(int(colour[4:6], 16) / 255, 4),
    }


def _size(text: str, wanted: float, factor: float, width: int, height: int) -> float:
    """Text+ size (a share of the width), shrunk to keep the line inside 86%."""

    longest = max((len(line) for line in text.split("\n")), default=1)
    share = wanted * min(width, height) / width
    return round(min(share, 0.86 / (max(1, longest) * factor)), 4)


def text_layers(
    phrase: Phrase, start: int, end: int, shot_start: int, shot_end: int,
    beats: list[int], width: int, height: int,
) -> list[dict]:
    """The Text+ layers for the part of a phrase that falls inside one shot."""

    local_end = shot_end - shot_start
    entering = start == shot_start
    unit = min(width, height) / height  # a share of the short side, as a y offset
    inside = [b - shot_start for b in beats if shot_start <= b < shot_end]

    def layer(words: str, size: float, colour: str, font: str = "Arial", style: str = "Bold",
              y: float = 0.5, **extra) -> dict:
        return {"words": words, "size": size, "font": font, "style": style, "x": 0.5,
                "y": round(y, 4), **_rgb(colour), **extra}

    def grow(first: float, last: float) -> list[float]:
        """The same smooth growth, continued across the shots of one phrase."""

        span = max(1, end - start)
        at = lambda frame: round(first + (last - first) * (frame - start) / span, 4)  # noqa: E731
        return [0, at(shot_start), local_end - 1, at(shot_end)]

    pop = {"scale": [0, 1.28, 4, 1.0]} if entering else {}
    look = phrase.look or "word"
    text = phrase.text
    if look in ("word", "punch", "question"):
        colour = {"word": WHITE, "punch": RED, "question": VIOLET}[look]
        return [layer(text, _size(text, 0.2, 0.52, width, height), colour, **pop)]
    if look == "giant":
        words = text.split()
        big, tag = words[0], " ".join(words[1:])
        size = _size(big, 0.4, 0.56, width, height)
        layers = [layer(big, size, INK, y=0.52, scale=grow(1.12, 1.0))]
        if tag:
            layers.append(layer(tag.title(), round(size * 0.34, 4), LIME, "Bahnschrift",
                                "SemiBold Condensed", y=0.52 - 0.14 * unit, **pop))
        return layers
    if look == "stack":
        first, second = two_lines(text.upper())
        size = _size(f"{first}\n{second}", 0.15, 0.74, width, height)
        middle = 0.5 - 0.1 * unit
        layers = [layer(first, size, RED, "Arial Black", "Regular", y=middle + 0.09 * unit,
                        scale=grow(1.0, 1.22))]
        if second:
            second_at = next((b for b in beats if start + 4 < b < end - 3),
                             start + min(9, (end - start) // 2))
            if shot_end > second_at:
                layers.append(layer(second, size, BLUE, "Arial Black", "Regular",
                                    y=middle - 0.09 * unit, scale=grow(1.0, 1.22),
                                    **{"from": max(0, second_at - shot_start)}))
        return layers
    if look == "type":
        shown = text.upper()
        typing = max(1, min(end - start, int(len(shown) * 3.2)))
        return [layer(shown, _size(shown, 0.13, 0.74, width, height), ORANGE, "Arial Black",
                      "Regular",
                      typed=[(shot_start - start) / typing, (shot_end - start) / typing])]
    if look == "hollow":
        shown = text.upper()
        size = _size(shown, 0.23, 0.76, width, height)
        flashes = sorted({0, *inside}) if entering else inside
        layers = [layer(shown, size, WHITE, "Arial Black", "Regular", outline=True, glow=True)]
        if flashes:  # it fills solid for an instant on each spike
            layers.append(layer(shown, size, WHITE, "Arial Black", "Regular", flashes=flashes))
        return layers
    shown = text.upper()
    return [layer(shown, _size(shown, 0.1, 0.74, width, height), RED, "Arial Black", "Regular",
                  glow=True)]


def build(job: Job, plan: Plan, media: list[Media], music: Path, folder: Path) -> dict:
    """Everything the Resolve script needs, in frames."""

    width, height = SIZES[_shape(job, media[0])]
    beats = [round(b * FPS) for b in plan.beats]
    segments = list(plan.segments)
    if plan.end_card:
        start, end = plan.end_card
        tail = segments[-1]
        segments.append(Segment(start, end, tail.clip, 0.0, "black", 0.0))
    shots = []
    for segment in segments:
        first, last = round(segment.start * FPS), round(segment.end * FPS)
        texts: list[dict] = []
        for phrase, begin, stop in plan.captions:
            begin_frame, stop_frame = round(begin * FPS), round(stop * FPS)
            if begin_frame < last and stop_frame > first:
                texts += text_layers(phrase, begin_frame, stop_frame, first, last, beats,
                                     width, height)
        shots.append({
            "clip": segment.clip + 1,
            "photo": media[segment.clip].is_photo,
            "offset": segment.offset,
            "at": first,
            "frames": max(1, last - first),
            "accent": segment.accent,
            "kick": 0.0 if segment.accent == "black" else round(0.05 + 0.11 * segment.strength, 4),
            "cdl": cdl(job.grade, segment.accent),
            "texts": texts,
        })
    stamp = datetime.now().strftime("%d-%m %H%M%S")
    name = f"CHERRY Reel {stamp}"
    result = {
        "name": name,
        "width": width,
        "height": height,
        "fps": FPS,
        "frames": round(plan.seconds * FPS),
        "clips": [str(m.path.resolve()) for m in media],
        "music": str(music.resolve()),
        "beats": [b for b in beats if 0 <= b < round(plan.seconds * FPS)],
        "shots": shots,
        "rays": str(folder / "cherry-rays.png"),
        "rays_width": RAYS_WIDTH,
        "report": str(folder / "cherry-reel-report.txt"),
    }
    if job.render:
        result["render"] = {"folder": str(job.output_folder.resolve()), "name": name}
    return result


def lua(value) -> str:
    """A Python value as a Lua literal. Strings are escaped, never executed."""

    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return repr(value)
    if isinstance(value, str):
        escaped = "".join(
            "\\\\" if c == "\\" else '\\"' if c == '"' else "\\n" if c == "\n"
            else f"\\{ord(c):03d}" if ord(c) < 32 or ord(c) == 127 else c
            for c in value
        )
        return f'"{escaped}"'
    if isinstance(value, dict):
        body = ", ".join(f"[{lua(str(k))}] = {lua(v)}" for k, v in value.items())
        return "{" + body + "}"
    if isinstance(value, list | tuple):
        return "{" + ", ".join(lua(item) for item in value) + "}"
    raise TypeError(f"Cannot write {type(value).__name__} to Lua.")


def _shape(job: Job, first: Media) -> str:
    shape = job.shape
    if not shape:
        ratio = first.width / first.height if first.height else 0.5625
        shape = "vertical" if ratio < 0.8 else "wide" if ratio > 1.5 else (
            "square" if ratio < 1.15 else "classic")
    if shape not in SIZES:
        raise ValueError("Shape must be one of: " + ", ".join(SIZES))
    return shape


@dataclass(frozen=True)
class Prepared:
    script: Path
    report: Path
    job: dict
    plan: Plan


def prepare(
    job: Job,
    progress: Callable[[str], None] = lambda _message: None,
    support: Path | None = None,
) -> Prepared:
    """Analyse the footage and write the script into Resolve's Scripts menu."""

    if not job.clips:
        raise ValueError("Give at least one video or picture.")
    if len(job.clips) > MAXIMUM_CLIPS:
        raise ValueError(f"Use at most {MAXIMUM_CLIPS} clips.")
    if job.grade not in GRADES:
        raise ValueError("Grade must be one of: " + ", ".join(GRADES))
    media = [probe(path) for path in job.clips]
    if not all(m.has_video for m in media):
        raise MediaError("Every clip needs a picture.")
    source = probe(job.music) if job.music else next(
        (m for m in media if m.has_audio and not m.is_photo), None)
    if source is None or not source.has_audio:
        raise MediaError("Add a music or voice track; the cuts follow its spikes.")
    length = min(job.seconds, MAXIMUM_SECONDS, source.seconds or job.seconds)
    if length < 2:
        raise ValueError("The sound is too short to edit; use at least two seconds.")
    support = support or resolve_folder()
    folder = support / "Fusion" / "Scripts" / "Utility"
    data = support / "CHERRY"
    folder.mkdir(parents=True, exist_ok=True)
    data.mkdir(parents=True, exist_ok=True)
    job.output_folder.mkdir(parents=True, exist_ok=True)

    progress("Listening for the beats...")
    plan = make_plan(
        onsets(samples(source.path, length)),
        length,
        [0.0 if m.is_photo else m.seconds for m in media],
        parse_phrases(job.text),
        job.handle.strip(),
    )
    progress("Writing the DaVinci Resolve script...")
    built = build(job, plan, media, source.path, data)
    width, height = built["width"], built["height"]
    Path(built["rays"]).write_bytes(ray_png(RAYS_WIDTH, round(RAYS_WIDTH * height / width)))
    Path(built["report"]).unlink(missing_ok=True)
    script = folder / f"{SCRIPT_NAME}.lua"
    script.write_text(
        f"local JOB = {lua(built)}\n\n{RUNTIME.read_text(encoding='utf-8')}",
        encoding="utf-8",
        newline="\n",
    )
    return Prepared(script, Path(built["report"]), built, plan)
