"""The words on screen: splitting a script into phrases and giving each a look."""

import re
from dataclasses import dataclass

LOOKS = ("word", "punch", "question", "giant", "stack", "type", "hollow", "handle")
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


def two_lines(text: str) -> tuple[str, str]:
    words = text.split()
    if len(words) < 2:
        return text, ""
    best = min(
        range(1, len(words)),
        key=lambda i: abs(len(" ".join(words[:i])) - len(" ".join(words[i:]))),
    )
    return " ".join(words[:best]), " ".join(words[best:])
