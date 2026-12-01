from cherry.core.models import ScreenPermission
from cherry.runtime.context import system_prompt
from cherry.runtime.preferences import PLAYFUL_STYLE
from cherry.runtime.speech import spoken_text

LONG = " ".join(f"This is sentence number {n} of a long reply." for n in range(30))


def test_an_instruction_is_spoken_in_two_sentences_at_most() -> None:
    said = spoken_text(f"Click New, gorgeous. Then look up. {LONG}", instruction=True)

    assert said == "Click New, gorgeous. Then look up."


def test_answers_and_lessons_have_longer_but_bounded_limits() -> None:
    answer, lesson = spoken_text(LONG), spoken_text(LONG, lesson=True)

    assert len(answer.split()) <= 60 < len(lesson.split()) <= 120
    assert answer.endswith(".") and lesson.endswith(".")


def test_the_first_sentence_is_never_cut_and_links_are_not_read() -> None:
    first = "word " * 50 + "end."

    assert spoken_text(first, instruction=True) == first
    assert "https" not in spoken_text("Open https://example.org/a now.")


def test_the_model_is_told_to_keep_instructions_short() -> None:
    prompt = system_prompt(ScreenPermission.ASK, PLAYFUL_STYLE)

    assert "at most 15 words" in prompt and "never in extra length" in prompt
