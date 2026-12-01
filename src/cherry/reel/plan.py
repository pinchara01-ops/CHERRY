"""Decide what happens in every segment between two spikes."""

from dataclasses import dataclass, field

from cherry.reel.beats import Beat, cut_times
from cherry.reel.typography import Phrase, choose_looks

# Colour-page values (ASC CDL) applied to every shot of a style.
GRADES = {
    "teal-orange": {"slope": "1.10 1.01 0.90", "offset": "-0.025 0.004 0.034",
                    "power": "1.04 1.02 1.00", "saturation": "1.18"},
    "bright-film": {"slope": "1.04 1.04 1.03", "offset": "0.014 0.012 0.016",
                    "power": "0.96 0.96 0.97", "saturation": "1.02"},
    "punchy": {"slope": "1.14 1.14 1.14", "offset": "-0.045 -0.045 -0.045",
               "power": "1.08 1.08 1.08", "saturation": "1.35"},
}
# Accents rotate on cuts, as in the reference edits.
ACCENTS = ("punch", "flash", "invert", "rays", "inset", "punch", "mono", "glitch", "duotone",
           "flash")
SHORTEST_ACCENT = 0.3


@dataclass(frozen=True)
class Segment:
    start: float
    end: float
    clip: int
    offset: float
    """Where in the source clip this shot begins."""
    accent: str
    strength: float

    @property
    def seconds(self) -> float:
        return self.end - self.start


@dataclass
class Plan:
    segments: list[Segment]
    captions: list[tuple[Phrase, float, float]]
    beats: list[float] = field(default_factory=list)
    end_card: tuple[float, float] | None = None
    seconds: float = 0.0


def make_plan(
    beats: list[Beat],
    length: float,
    clip_lengths: list[float],
    phrases: list[Phrase],
    handle: str = "",
) -> Plan:
    if not clip_lengths:
        raise ValueError("Give at least one video or picture.")
    card = 1.4 if handle and length > 4 else 0.0
    body = length - card
    times = cut_times(beats, body)
    segments: list[Segment] = []
    used = [0.0] * len(clip_lengths)
    for number, (start, end) in enumerate(zip(times, times[1:], strict=False)):
        clip = number % len(clip_lengths)
        available = clip_lengths[clip]
        needed = end - start
        offset = used[clip]
        if available <= 0:
            offset = 0.0  # a picture
        elif offset + needed > available:
            offset = max(0.0, (offset % max(0.1, available - needed)) if
                         available > needed else 0.0)
        # step forward through the clip so repeats show something new
        used[clip] = offset + needed + max(0.4, available / 7 if available > 0 else 0)
        strength = max(
            (b.strength for b in beats if abs(b.seconds - start) < 0.06), default=0.4
        )
        accent = ACCENTS[number % len(ACCENTS)] if needed >= SHORTEST_ACCENT else "punch"
        segments.append(Segment(start, end, clip, round(offset, 3), accent, strength))
    captions: list[tuple[Phrase, float, float]] = []
    phrases = choose_looks(phrases)
    if phrases:
        if len(phrases) > len(segments):
            raise ValueError(
                f"{len(phrases)} phrases do not fit {len(segments)} beats. Use fewer "
                "phrases or a longer edit."
            )
        # Longer phrases hold for more beats; every phrase starts on a cut.
        weights = [max(1.0, len(p.text.split()) ** 0.7) for p in phrases]
        total = sum(weights)
        edges = [0]
        running = 0.0
        for index, weight in enumerate(weights[:-1], 1):
            running += weight
            wanted = round(running / total * len(segments))
            edges.append(min(len(segments) - (len(phrases) - index),
                             max(edges[-1] + 1, wanted)))
        edges.append(len(segments))
        for phrase, first, after in zip(phrases, edges, edges[1:], strict=False):
            captions.append((phrase, segments[first].start, segments[after - 1].end))
    end_card = (body, length) if card else None
    if end_card:
        captions.append((Phrase(handle, "handle"), body, length))
    return Plan(segments, captions, [b.seconds for b in beats], end_card, length)
