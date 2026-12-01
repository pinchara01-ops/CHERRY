import array
import asyncio
import math
import shutil
import subprocess
from pathlib import Path

import pytest

from cherry.files.access import SharedFolders
from cherry.reel.beats import RATE, cut_times, onsets
from cherry.reel.plan import ACCENTS, GRADES, make_plan
from cherry.reel.render import Job, probe, render, segment_filter
from cherry.reel.tool import ReelToolExecutor, reel_tool_definitions
from cherry.reel.typography import Phrase, choose_looks, events, parse_phrases


def clicks(times: list[float], seconds: float) -> array.array:
    data = array.array("h", [0]) * int(RATE * seconds)
    for at in times:
        for n in range(int(RATE * 0.08)):
            index = int(at * RATE) + n
            if index < len(data):
                data[index] = int(20000 * math.exp(-n / 150) * math.sin(n / 2))
    return data


def test_cuts_follow_the_spikes() -> None:
    hits = [0.8, 1.6, 2.4, 3.2, 4.0]
    found = onsets(clicks(hits, 5.0))

    assert [round(b.seconds, 1) for b in found] == hits
    times = cut_times(found, 5.0)
    assert times[0] == 0.0 and times[-1] == 5.0
    assert all(0.45 <= b - a <= 1.65 for a, b in zip(times, times[1:], strict=False))
    assert abs(times[1] - 0.8) < 0.05


def test_silence_still_gives_even_cuts() -> None:
    times = cut_times(onsets(array.array("h", [0]) * RATE * 6), 6.0)

    assert times[1] == 1.6 and times[-1] == 6.0


def test_phrases_start_on_cuts_in_order_and_cover_the_edit() -> None:
    plan = make_plan(
        onsets(clicks([n * 0.7 for n in range(1, 14)], 10)),
        10.0, [4.0, 0.0], parse_phrases("go | no way back | type: home"), "@me",
    )
    cuts = [s.start for s in plan.segments]

    starts = [start for _p, start, _e in plan.captions[:-1]]
    assert starts == sorted(starts) and all(s in cuts for s in starts)
    assert plan.captions[0][1] == 0.0 and plan.captions[-1][0].look == "handle"
    assert plan.captions[-2][2] == plan.end_card[0]
    assert all(s.offset >= 0 for s in plan.segments)
    with pytest.raises(ValueError):
        make_plan([], 3.0, [1.0], [Phrase("x")] * 9)


def test_looks_are_chosen_and_stay_inside_the_frame() -> None:
    chosen = choose_looks(parse_phrases("hi | two words | is this real? | hollow: wow"))

    assert [p.look for p in chosen] == ["word", "punch", "question", "hollow"]
    long = events(Phrase("an extremely long phrase indeed " * 2, "word"), 0, 1, 540, 960, [])
    size = int(long[0].split("\\fs")[1].split("\\")[0])
    assert size * 0.52 * 60 <= 540
    hostile = events(Phrase("{\\p1}x", "word"), 0, 1, 540, 960, [])[0]
    assert "(/p1)x" in hostile
    assert len(events(Phrase("wow", "hollow"), 0, 1, 540, 960, [0.4, 0.7])) == 5


needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg not installed")


@needs_ffmpeg
def test_a_real_edit_is_rendered_with_every_accent(tmp_path) -> None:
    def make(*arguments: str) -> None:
        subprocess.run(["ffmpeg", "-v", "error", "-y", *arguments], check=True, cwd=tmp_path)

    make("-f", "lavfi", "-i", "testsrc2=s=320x568:r=30:d=3", "a.mp4")
    make("-f", "lavfi", "-i", "smptebars=s=640x360:d=1", "-frames:v", "1", "b.png")
    make("-f", "lavfi", "-i", "aevalsrc='0.8*sin(2*PI*90*t)*exp(-12*mod(t\\,0.6))':d=7",
         "beat.wav")
    job = Job(
        (tmp_path / "a.mp4", tmp_path / "b.png"), tmp_path / "out" / "edit.mp4",
        tmp_path / "beat.wav", "hi | two words | stack: not looking back | hollow: wow | "
        "type: home", "@me", "teal-orange", "vertical", 7.0, 0.25,
    )

    plan = render(job)
    made = probe(job.output)

    assert {s.accent for s in plan.segments} >= set(ACCENTS[:6])
    assert (made.width, made.height) == (270, 480) and made.has_audio
    assert abs(made.seconds - 7.0) < 0.25
    for accent in set(ACCENTS):
        assert "[out]" in segment_filter(plan.segments[0].__class__(
            0, 1, 0, 0, accent, 1.0), 270, 480, next(iter(GRADES)))
    with pytest.raises(ValueError):
        render(Job((tmp_path / "a.mp4",), tmp_path / "a.mp4", tmp_path / "beat.wav"))


def test_the_tool_only_reads_shared_folders_and_never_overwrites(tmp_path) -> None:
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "clip.mp4").write_bytes(b"x")
    (shared / "notes.txt").write_bytes(b"x")
    (tmp_path / "private.mp4").write_bytes(b"x")
    folders = SharedFolders()
    assert reel_tool_definitions(folders) == []
    folders.add(shared)
    jobs: list[Job] = []

    class Done:
        segments = beats = captions = []

    executor = ReelToolExecutor(folders, run=lambda job, *_: jobs.append(job) or Done())
    tool = reel_tool_definitions(folders)[0]
    asyncio.run(executor.execute(tool, {"clips": [str(shared / "clip.mp4")]}))

    assert jobs[0].output == shared / "cherry-edits" / "clip-edit-1.mp4"
    for bad in (tmp_path / "private.mp4", shared / "notes.txt"):
        with pytest.raises((ValueError, PermissionError)):
            executor.job({"clips": [str(bad)]})
    assert tool.risk.value == "external" and Path(jobs[0].clips[0]).name == "clip.mp4"
