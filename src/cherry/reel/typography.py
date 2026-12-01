"""The on-screen words, as an ASS subtitle file that FFmpeg draws.

Each look has a fixed place, size and motion, so type is composed rather than
scattered: one idea at a time, centred in the safe area, entering on a beat.
"""

import re
from dataclasses import dataclass

LOOKS = ("word", "punch", "question", "giant", "stack", "type", "hollow", "handle")
# Colours are RRGGBB.
WHITE, RED, VIOLET, BLUE = "F4F1EA", "D7102A", "2E16D8", "2A18D0"
LIME, MINT, INK, ORANGE = "C8F02B", "3BF08F", "1D1D1F", "F0531C"
HEAVY, MEDIUM, NARROW = "Arial Black", "Arial", "Bahnschrift SemiBold Condensed"


@dataclass(frozen=True)
class Phrase:
    text: str
    look: str = ""


def parse_phrases(text: str) -> list[Phrase]:
    """"one | stack: two three | type: name" - a look may lead each phrase."""

    phrases = []
    for part in re.split(r"\||\n", text):
        part = part.strip()
        if not part:
            continue
        match = re.match(rf"^({'|'.join(LOOKS)})\s*:\s*(.+)$", part, re.IGNORECASE)
        if match:
            phrases.append(Phrase(match[2].strip(), match[1].lower()))
        else:
            phrases.append(Phrase(part))
    return phrases


def choose_looks(phrases: list[Phrase]) -> list[Phrase]:
    """Fill in looks by length and position, in an order that builds."""

    rotation = {1: ("word", "giant", "hollow"), 2: ("punch", "type", "word"),
                3: ("stack", "question", "stack")}
    used = {1: 0, 2: 0, 3: 0}
    chosen = []
    for phrase in phrases:
        if phrase.look:
            chosen.append(phrase)
            continue
        size = min(3, len(phrase.text.split()))
        look = rotation[size][used[size] % len(rotation[size])]
        used[size] += 1
        if size == 3 and phrase.text.endswith("?"):
            look = "question"
        chosen.append(Phrase(phrase.text, look))
    return chosen


def stamp(seconds: float) -> str:
    centis = max(0, round(seconds * 100))
    hours, centis = divmod(centis, 360000)
    minutes, centis = divmod(centis, 6000)
    secs, centis = divmod(centis, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"


def colour(rgb: str) -> str:
    return f"&H{rgb[4:6]}{rgb[2:4]}{rgb[0:2]}&"


def safe(text: str) -> str:
    return text.replace("\\", "/").replace("{", "(").replace("}", ")")


def fit(text: str, wanted: float, width: int, factor: float) -> int:
    """The wanted size, shrunk so the longest line stays inside 88% of the width."""

    longest = max((len(line) for line in text.split("\\N")), default=1)
    return max(12, round(min(wanted, 0.88 * width / (max(1, longest) * factor))))


def two_lines(text: str) -> tuple[str, str]:
    words = text.split()
    if len(words) < 2:
        return text, ""
    best = min(
        range(1, len(words)),
        key=lambda i: abs(len(" ".join(words[:i])) - len(" ".join(words[i:]))),
    )
    return " ".join(words[:best]), " ".join(words[best:])


def events(phrase: Phrase, start: float, end: float, width: int, height: int,
           beats: list[float]) -> list[str]:
    """The dialogue lines for one phrase shown from `start` to `end`."""

    cx, cy = width // 2, height // 2
    text = safe(phrase.text)
    base = min(width, height)

    def line(body: str, tags: str, begin: float = start, stop: float = end,
             layer: int = 1) -> str:
        return (f"Dialogue: {layer},{stamp(begin)},{stamp(stop)},Base,,0,0,0,,"
                f"{{{tags}}}{body}")

    def look(font: str, size: int, fill: str, x: int = cx, y: int = cy,
             extra: str = "") -> str:
        return (f"\\an5\\pos({x},{y})\\fn{font}\\fs{size}\\1c{colour(fill)}"
                f"\\bord0\\shad0{extra}")

    pop = "\\fscx128\\fscy128\\t(0,110,\\fscx100\\fscy100)"
    name = phrase.look or "word"
    if name in ("word", "punch", "question"):
        fill = {"word": WHITE, "punch": RED, "question": VIOLET}[name]
        size = fit(text, base * 0.2, width, 0.52)
        return [line(text, look(MEDIUM, size, fill, extra=pop + "\\b1"))]
    if name == "giant":
        words = text.split()
        big, tag = words[0], " ".join(words[1:])
        size = fit(big, base * 0.42, width, 0.55)
        result = [line(big, look(MEDIUM, size, INK, y=cy - base // 20,
                                 extra="\\b1\\fscx112\\fscy112\\t(0,900,\\fscx100\\fscy100)"))]
        if tag:
            result.append(line(tag.title(), look(NARROW, round(size * 0.34), LIME,
                                                 y=cy + round(size * 0.46), extra=pop), layer=2))
        return result
    if name == "stack":
        first, second = two_lines(text.upper())
        size = fit(f"{first}\\N{second}", base * 0.16, width, 0.74)
        grow = f"\\t(0,{int((end - start) * 1000)},\\fscx122\\fscy122)"
        gap = round(size * 0.9)
        result = [line(first, look(HEAVY, size, RED, y=cy - gap // 2 + base // 10,
                                   extra="\\fsp-3" + grow))]
        if second:
            later = next((b for b in beats if start + 0.12 < b < end - 0.1),
                         start + min(0.3, (end - start) / 2))
            result.append(line(second, look(HEAVY, size, BLUE, y=cy + gap // 2 + base // 10,
                                            extra="\\fsp-3\\blur6\\t(0,160,\\blur0)" + grow),
                               begin=later))
        return result
    if name == "type":
        shown = text.upper()
        size = fit(shown, base * 0.14, width, 0.74)
        step = min(0.11, (end - start) * 0.6 / max(1, len(shown)))
        body = "".join(
            f"{{\\alpha&HFF&\\t({int(i * step * 1000)},{int(i * step * 1000) + 1},"
            f"\\alpha&H00&)}}{letter}"
            for i, letter in enumerate(shown)
        )
        return [line(body, look(HEAVY, size, ORANGE, extra="\\bord2\\3c&HFFFFFF&"))]
    if name == "hollow":
        shown = text.upper()
        size = fit(shown, base * 0.24, width, 0.76)
        outline = (f"\\an5\\pos({cx},{cy})\\fn{HEAVY}\\fs{size}\\1a&HFF&"
                   f"\\3c{colour(WHITE)}\\shad0")
        result = [line(shown, outline + f"\\bord{max(2, size // 38)}", layer=2),
                  line(shown, outline + f"\\bord{max(6, size // 12)}\\blur{max(8, size // 9)}"
                                        "\\3a&H70&", layer=1)]
        # It fills solid for an instant on each spike.
        for beat in [start] + [b for b in beats if start < b < end - 0.08]:
            result.append(line(shown, look(HEAVY, size, WHITE, extra="\\blur1"),
                               begin=beat, stop=min(end, beat + 0.08), layer=3))
        return result
    # handle: the end card
    size = fit(text.upper(), base * 0.1, width, 0.74)
    glow = look(HEAVY, size, RED, extra=f"\\fad(120,200)\\3c{colour(RED)}\\bord14\\blur18"
                                        "\\3a&H90&")
    return [line(text.upper(), glow, layer=1),
            line(text.upper(), look(HEAVY, size, RED, extra="\\fad(120,200)"), layer=2)]


def document(lines: list[str], width: int, height: int) -> str:
    return "\n".join(
        [
            "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {width}",
            f"PlayResY: {height}", "ScaledBorderAndShadow: yes", "WrapStyle: 2", "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
            "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, "
            "Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, "
            "MarginV, Encoding",
            "Style: Base,Arial,60,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,"
            "100,0,0,1,0,0,5,0,0,0,1",
            "", "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
            *lines, "",
        ]
    )
