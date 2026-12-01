"""What is read aloud: shorter than what is written, so it never trails behind."""

import re

from cherry.runtime.links import without_links

# (sentences, words)
INSTRUCTION = (2, 30)
ANSWER = (3, 60)
LESSON = (8, 120)

_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def spoken_text(text: str, *, instruction: bool = False, lesson: bool = False) -> str:
    """The opening sentences of a reply, within the limit for its kind.

    Whole sentences only; the first is always said, and the rest stays on screen.
    """

    sentences, words = LESSON if lesson else INSTRUCTION if instruction else ANSWER
    chosen: list[str] = []
    used = 0
    for sentence in _SENTENCE.split(without_links(text).strip()):
        length = len(sentence.split())
        if chosen and (len(chosen) >= sentences or used + length > words):
            break
        chosen.append(sentence)
        used += length
    return " ".join(chosen)
