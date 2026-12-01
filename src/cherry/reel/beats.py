"""Find where the sound spikes, so cuts and type land on it."""

import array
import math
import subprocess
from dataclasses import dataclass
from pathlib import Path

from cherry.reel.media import HIDDEN, MediaError, tool

RATE = 8000
HOP = 256
MINIMUM_GAP = 0.22


@dataclass(frozen=True)
class Beat:
    seconds: float
    strength: float
    """0 to 1, relative to the strongest spike."""


def samples(path: Path, limit: float) -> array.array:
    result = subprocess.run(
        [tool("ffmpeg"), "-v", "error", "-t", f"{limit:.3f}", "-i", str(path), "-vn",
         "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"],
        capture_output=True, creationflags=HIDDEN, check=False,
    )
    if result.returncode or not result.stdout:
        raise MediaError(f"No sound could be read from {path.name}.")
    data = array.array("h")
    data.frombytes(result.stdout[: len(result.stdout) // 2 * 2])
    return data


def onsets(data: array.array) -> list[Beat]:
    """Sudden rises in loudness, with the low end (kick and bass) counted extra."""

    loud: list[float] = []
    low: list[float] = []
    smooth = 0.0
    for start in range(0, len(data) - HOP, HOP):
        total = bass = 0.0
        for value in data[start : start + HOP]:
            smooth += 0.08 * (value - smooth)  # a gentle low-pass, about 100 Hz
            total += value * value
            bass += smooth * smooth
        loud.append(math.log1p(math.sqrt(total / HOP)))
        low.append(math.log1p(math.sqrt(bass / HOP)))
    rise = [0.0] + [
        max(0.0, loud[i] - loud[i - 1]) + 1.5 * max(0.0, low[i] - low[i - 1])
        for i in range(1, len(loud))
    ]
    window = int(0.6 * RATE / HOP)
    found: list[Beat] = []
    for index, value in enumerate(rise):
        around = rise[max(0, index - window) : index + window + 1]
        average = sum(around) / len(around)
        spread = math.sqrt(sum((v - average) ** 2 for v in around) / len(around))
        peak = value == max(rise[max(0, index - 3) : index + 4])
        if not (peak and value > average + 1.1 * spread and value > 0.15):
            continue
        at = index * HOP / RATE
        if found and at - found[-1].seconds < MINIMUM_GAP:
            if value > found[-1].strength:
                found[-1] = Beat(at, value)
            continue
        found.append(Beat(at, value))
    top = max((beat.strength for beat in found), default=1.0)
    return [Beat(round(b.seconds, 3), round(b.strength / top, 3)) for b in found]


def cut_times(
    beats: list[Beat], length: float, shortest: float = 0.45, longest: float = 1.6
) -> list[float]:
    """Segment boundaries from 0 to `length`: on spikes, never too quick or too slow."""

    times = [0.0]
    pending = sorted(beats, key=lambda b: b.seconds)
    while length - times[-1] > shortest:
        last = times[-1]
        window = [b for b in pending if last + shortest <= b.seconds <= last + longest]
        if window:
            # the strongest spike coming up; earlier wins a near tie
            chosen = max(window, key=lambda b: b.strength - 0.15 * (b.seconds - last)).seconds
        else:
            chosen = last + longest
        if length - chosen < shortest:
            break
        times.append(round(chosen, 3))
    times.append(round(length, 3))
    return times
