import array
import asyncio
import math
import shutil
import subprocess
from pathlib import Path

import pytest

from cherry.files.access import SharedFolders
from cherry.reel.beats import RATE, cut_times, onsets
from cherry.reel.davinci import Job, cdl, lua, prepare, ray_png, text_layers
from cherry.reel.plan import GRADES, make_plan
from cherry.reel.tool import ReelToolExecutor, reel_tool_definitions
from cherry.reel.typography import Phrase, choose_looks, parse_phrases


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
    long = text_layers(Phrase("an extremely long phrase indeed " * 2, "word"), 0, 30, 0, 30,
                       [], 1080, 1920)[0]
    assert long["size"] * 0.52 * len(long["words"]) <= 0.87
    hollow = text_layers(Phrase("wow", "hollow"), 0, 30, 0, 30, [12, 21, 40], 1080, 1920)
    assert hollow[0]["outline"] and hollow[1]["flashes"] == [0, 12, 21]


def test_a_phrase_carries_on_across_shots() -> None:
    first = text_layers(Phrase("go home now", "type"), 0, 60, 0, 20, [], 1080, 1080)[0]
    second = text_layers(Phrase("go home now", "type"), 0, 60, 20, 60, [], 1080, 1080)[0]
    assert first["typed"][1] == second["typed"][0]

    early = text_layers(Phrase("so far gone", "stack"), 0, 60, 0, 20, [30], 1080, 1080)
    later = text_layers(Phrase("so far gone", "stack"), 0, 60, 20, 60, [30], 1080, 1080)
    assert len(early) == 1 and len(later) == 2 and later[1]["from"] == 10
    assert early[0]["scale"][3] == later[0]["scale"][1]


def test_text_cannot_break_out_of_the_script() -> None:
    hostile = 'a"; os.execute("calc") --\n\\'

    written = lua({"words": hostile})

    assert written == '{["words"] = "a\\"; os.execute(\\"calc\\") --\\n\\\\"}'
    assert lua([1, 0.5, True]) == "{1, 0.5, true}"


def test_grades_and_accents_become_colour_page_values() -> None:
    assert cdl("teal-orange", "punch") == GRADES["teal-orange"]
    assert cdl("punchy", "mono")["saturation"] == "0"
    assert cdl("bright-film", "black")["slope"] == "0 0 0"
    assert ray_png(8, 8).startswith(b"\x89PNG")


needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg not installed")


@needs_ffmpeg
def test_a_resolve_script_is_written_for_the_whole_edit(tmp_path) -> None:
    def make(*arguments: str) -> None:
        subprocess.run(["ffmpeg", "-v", "error", "-y", *arguments], check=True, cwd=tmp_path)

    make("-f", "lavfi", "-i", "testsrc2=s=320x568:r=30:d=3", "a.mp4")
    make("-f", "lavfi", "-i", "aevalsrc='0.8*sin(2*PI*90*t)*exp(-12*mod(t\\,0.6))':d=7",
         "beat.wav")
    job = Job((tmp_path / "a.mp4",), tmp_path / "out", tmp_path / "beat.wav",
              "hi | stack: not looking back | hollow: wow", "@me", "teal-orange", "", 7.0)

    ready = prepare(job, support=tmp_path / "Support")
    shots = ready.job["shots"]

    assert ready.script.name == "CHERRY Reel.lua" and "Utility" in ready.script.parts
    assert (ready.job["width"], ready.job["height"]) == (1080, 1920)
    assert shots[0]["at"] == 0 and shots[-1]["accent"] == "black"
    assert all(a["at"] + a["frames"] == b["at"] for a, b in zip(shots, shots[1:], strict=False))
    assert shots[-1]["at"] + shots[-1]["frames"] == ready.job["frames"] == 210
    assert all(shot["texts"] for shot in shots)
    script = ready.script.read_text(encoding="utf-8")
    assert script.startswith("local JOB = {") and "AddFusionComp" in script
    with pytest.raises(ValueError):
        prepare(Job((tmp_path / "a.mp4",), tmp_path / "out", grade="neon"),
                support=tmp_path / "Support")


def test_the_tool_only_reads_shared_folders(tmp_path) -> None:
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "clip.mp4").write_bytes(b"x")
    (shared / "notes.txt").write_bytes(b"x")
    (tmp_path / "private.mp4").write_bytes(b"x")
    folders = SharedFolders()
    assert reel_tool_definitions(folders) == []
    folders.add(shared)
    jobs: list[Job] = []

    class Ready:
        class plan:
            segments = beats = []

    executor = ReelToolExecutor(folders, run=lambda job, *_: jobs.append(job) or Ready())
    tool = reel_tool_definitions(folders)[0]
    answer = asyncio.run(executor.execute(tool, {"clips": [str(shared / "clip.mp4")]}))

    assert jobs[0].output_folder == shared / "cherry-edits" and "NOT built yet" in answer
    for bad in (tmp_path / "private.mp4", shared / "notes.txt"):
        with pytest.raises((ValueError, PermissionError)):
            executor.job({"clips": [str(bad)]})
    assert tool.risk.value == "external" and Path(jobs[0].clips[0]).name == "clip.mp4"
