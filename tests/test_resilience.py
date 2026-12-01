import asyncio

from cherry.desktop.fake import FakeDesktop, fake_observation
from cherry.desktop.windows_environment import QuietApps
from cherry.providers.client import ModelTurn
from cherry.runtime.memory import ConversationMemory
from cherry.runtime.pipeline import TurnPipeline


class Session:
    def __init__(self, text: str) -> None:
        self.text = text

    async def start(self, *_arguments) -> ModelTurn:
        return ModelTurn(self.text, ())


class Refusing(FakeDesktop):
    """Windows refuses to move the pointer, as when an elevated window is in front."""

    def move_pointer(self, x: int, y: int) -> None:
        raise PermissionError("Access is denied")


def run(text: str, desktop: FakeDesktop):
    messages: list[str] = []
    pipeline = TurnPipeline(
        lambda: Session(text), desktop, ConversationMemory(), progress=messages.append
    )
    return asyncio.run(pipeline.run("show me")), messages


def test_a_refused_pointer_move_does_not_lose_the_answer() -> None:
    result, messages = run("Click it. [POINT:200,150:spot]", Refusing([fake_observation()]))

    assert result.text == "Click it." and result.point is not None
    assert result.shapes and sum("move the pointer" in m for m in messages) == 1


def test_a_refused_move_during_a_drag_demonstration_is_survived() -> None:
    result, _messages = run(
        "Drag it. [ARROW:100,100,300,200:drag] [POINT:none]", Refusing([fake_observation()])
    )

    assert result.text == "Drag it." and [s.kind.value for s in result.shapes] == ["arrow"]


def test_an_app_with_no_controls_is_not_asked_again_for_a_while() -> None:
    now = [0.0]
    quiet = QuietApps(lambda: now[0])

    assert not quiet.skip("Resolve.exe")
    quiet.record("Resolve.exe", 0)
    assert not quiet.skip("Resolve.exe")
    quiet.record("Resolve.exe", 0)
    assert quiet.skip("resolve.exe")
    now[0] = 601
    assert not quiet.skip("Resolve.exe")
    quiet.record("Resolve.exe", 0)
    quiet.record("Resolve.exe", 5)  # it started reporting controls
    assert not quiet.skip("Resolve.exe")
