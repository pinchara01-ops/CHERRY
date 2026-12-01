"""Turn a plan into a video: one FFmpeg pass per shot, then type and sound on top."""

import math
import subprocess
import tempfile
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from cherry.reel import typography
from cherry.reel.beats import onsets, samples
from cherry.reel.media import HIDDEN, Media, MediaError, probe, tool
from cherry.reel.plan import GRADES, Plan, Segment, make_plan

FPS = 30
SIZES = {"vertical": (1080, 1920), "wide": (1920, 1080), "square": (1080, 1080),
         "classic": (1440, 1080)}
MAXIMUM_SECONDS = 90
MAXIMUM_CLIPS = 30


@dataclass(frozen=True)
class Job:
    clips: tuple[Path, ...]
    output: Path
    music: Path | None = None
    text: str = ""
    handle: str = ""
    grade: str = "bright-film"
    shape: str = ""
    seconds: float = 15.0
    scale: float = 1.0
    """Below 1 renders a smaller, quicker preview."""


def ray_picture(width: int, height: int) -> bytes:
    """Warm light rays from the upper right, as a PPM image on black."""

    sx, sy = width * 0.82, height * 0.08
    reach = math.hypot(width, height)
    pixels = bytearray()
    for y in range(height):
        for x in range(width):
            dx, dy = x - sx, y - sy
            far = math.hypot(dx, dy) / reach
            angle = math.atan2(dy, dx)
            beam = max(0.0, math.sin(angle * 17)) ** 3 + 0.6 * max(
                0.0, math.sin(angle * 29 + 1.3)) ** 4
            glow = math.exp(-far * 7) * 1.4 + beam * math.exp(-far * 1.7) * 0.75
            level = min(1.0, glow)
            pixels += bytes((int(255 * level), int(205 * level), int(135 * level)))
    return b"P6\n%d %d\n255\n" % (width, height) + bytes(pixels)


def segment_filter(segment: Segment, width: int, height: int, grade: str) -> str:
    """The video chain for one shot. Input 0 is the clip; input 1 is the rays picture."""

    seconds = segment.seconds
    fill = (f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},setsar=1,fps={FPS}")
    base = f"[0:v]{fill},{GRADES[grade]}"
    accent = segment.accent
    # Every cut lands with a zoom that settles; stronger spikes hit harder.
    kick = 0.05 + 0.11 * segment.strength
    zoom = (f"scale=w='2*trunc({width}*(1+{kick:.3f}*exp(-t*11)+0.012*t)/2)':"
            f"h='2*trunc({height}*(1+{kick:.3f}*exp(-t*11)+0.012*t)/2)':eval=frame,"
            f"crop={width}:{height}")
    chain = f"{base},{zoom}"
    if accent == "flash":
        chain += f",eq=brightness='{0.35 + 0.45 * segment.strength:.2f}*exp(-t*16)':eval=frame"
    elif accent == "invert":
        chain += ",negate=enable='lt(t,0.1)'"
    elif accent == "mono":
        chain += ",hue=s=0,eq=contrast=1.35:brightness=0.03"
    elif accent == "duotone":
        chain += (",hue=s=0,eq=contrast=1.4,"
                  "curves=r='0/0.35 0.5/0.86 1/1':g='0/0 0.5/0.35 1/0.96':"
                  "b='0/0.04 0.5/0.4 1/0.94'")
    elif accent == "glitch":
        shift = max(4, width // 70)
        chain += (f",rgbashift=rh={shift}:bh=-{shift}:enable='lt(t,0.18)',"
                  "noise=alls=24:allf=t:enable='lt(t,0.14)'")
    if accent == "inset":
        inner_w, inner_h = 2 * (width * 39 // 100), 2 * (height * 36 // 100)
        return (
            f"{chain},split[back][front];[back]boxblur=14:2,eq=brightness=0.16:saturation=0.35"
            f"[soft];[front]scale={inner_w}:{inner_h}[small];"
            f"[soft][small]overlay=(W-w)/2:(H-h)/2:shortest=1,"
            f"trim=duration={seconds:.3f},setpts=PTS-STARTPTS,format=yuv420p[out]"
        )
    if accent == "rays":
        fade = min(0.55, seconds * 0.8)
        return (
            f"{chain},format=gbrp[shot];"
            f"[1:v]scale={width}:{height},fps={FPS},format=gbrp,"
            f"fade=t=out:st=0.08:d={fade:.3f}[light];"
            f"[shot][light]blend=all_mode=screen:shortest=1,"
            f"trim=duration={seconds:.3f},setpts=PTS-STARTPTS,format=yuv420p[out]"
        )
    return f"{chain},trim=duration={seconds:.3f},setpts=PTS-STARTPTS,format=yuv420p[out]"


class Runner:
    """Runs FFmpeg, and kills it if the work is cancelled."""

    def __init__(self, cancelled: threading.Event | None = None) -> None:
        self.cancelled = cancelled or threading.Event()

    def __call__(self, arguments: Sequence[str], folder: Path) -> None:
        process = subprocess.Popen(
            [tool("ffmpeg"), "-hide_banner", "-v", "error", "-y", *arguments],
            cwd=folder, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            creationflags=HIDDEN,
        )
        while True:
            if self.cancelled.is_set():
                process.kill()
                process.communicate()
                raise MediaError("The edit was stopped.")
            try:
                _out, errors = process.communicate(timeout=0.3)
                break
            except subprocess.TimeoutExpired:
                continue
        if process.returncode:
            message = errors.decode("utf-8", "replace").strip().splitlines()
            raise MediaError("FFmpeg failed: " + " | ".join(message[-4:]))


def _size(job: Job, first: Media) -> tuple[int, int]:
    shape = job.shape
    if not shape:
        ratio = first.width / first.height if first.height else 0.5625
        shape = "vertical" if ratio < 0.8 else "wide" if ratio > 1.5 else (
            "square" if ratio < 1.15 else "classic")
    if shape not in SIZES:
        raise ValueError("Shape must be one of: " + ", ".join(SIZES))
    width, height = SIZES[shape]
    scale = min(1.0, max(0.2, job.scale))
    return 2 * round(width * scale / 2), 2 * round(height * scale / 2)


def render(
    job: Job,
    progress: Callable[[str], None] = lambda _message: None,
    cancelled: threading.Event | None = None,
) -> Plan:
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
    output = job.output.resolve()
    if output in {m.path.resolve() for m in [*media, source]}:
        raise ValueError("The output must be a new file, not one of the inputs.")
    length = min(job.seconds, MAXIMUM_SECONDS, source.seconds or job.seconds)
    if length < 2:
        raise ValueError("The sound is too short to edit; use at least two seconds.")

    progress("Listening for the beats...")
    beats = onsets(samples(source.path, length))
    plan = make_plan(
        beats,
        length,
        [0.0 if m.is_photo else m.seconds for m in media],
        typography.parse_phrases(job.text),
        job.handle.strip(),
    )
    width, height = _size(job, media[0])
    run = Runner(cancelled)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="cherry-reel-") as name:
        work = Path(name)
        (work / "rays.ppm").write_bytes(ray_picture(270, round(270 * height / width)))
        parts = []
        for number, segment in enumerate(plan.segments, 1):
            progress(f"Cutting shot {number} of {len(plan.segments)}...")
            item = media[segment.clip]
            looping = ["-loop", "1"] if item.is_photo else ["-stream_loop", "-1"]
            part = f"shot{number:03d}.mp4"
            run(
                [*looping, "-ss", f"{segment.offset:.3f}", "-t", f"{segment.seconds + 0.2:.3f}",
                 "-i", str(item.path.resolve()), "-loop", "1", "-t",
                 f"{segment.seconds + 0.2:.3f}", "-i", "rays.ppm", "-filter_complex",
                 segment_filter(segment, width, height, job.grade), "-map", "[out]", "-an",
                 "-frames:v", str(max(1, round(segment.end * FPS) - round(segment.start * FPS))),
                 "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", part],
                work,
            )
            parts.append(part)
        if plan.end_card:
            start, end = plan.end_card
            run(
                ["-f", "lavfi", "-i", f"color=c=black:s={width}x{height}:r={FPS}",
                 "-frames:v", str(round(end * FPS) - round(start * FPS)), "-c:v", "libx264",
                 "-preset", "veryfast", "-pix_fmt", "yuv420p", "-crf", "18", "card.mp4"],
                work,
            )
            parts.append("card.mp4")
        (work / "list.txt").write_text(
            "".join(f"file '{part}'\n" for part in parts), encoding="utf-8")
        lines: list[str] = []
        for phrase, start, end in plan.captions:
            lines += typography.events(phrase, start, end, width, height, plan.beats)
        (work / "type.ass").write_text(
            typography.document(lines, width, height), encoding="utf-8-sig")
        progress("Adding the typography and sound...")
        fade = max(0.0, plan.seconds - 0.6)
        finished = work / "finished.mp4"
        run(
            ["-f", "concat", "-safe", "0", "-i", "list.txt", "-i", str(source.path.resolve()),
             "-vf", "ass=type.ass", "-af", f"afade=t=out:st={fade:.3f}:d=0.6",
             "-map", "0:v:0", "-map", "1:a:0", "-t", f"{plan.seconds:.3f}", "-c:v", "libx264",
             "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac",
             "-b:a", "192k", "-movflags", "+faststart", finished.name],
            work,
        )
        output.write_bytes(finished.read_bytes())
    progress("Edit finished.")
    return plan
