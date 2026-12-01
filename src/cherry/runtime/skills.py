"""Repeated screen tasks, saved as skills that replay without calling the model."""

import json
import os
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from cherry.core.observation import Observation
from cherry.desktop.environment import DesktopEnvironment
from cherry.runtime import desktop_tools, safety

REPEATS_BEFORE_OFFER = 3
HISTORY_LIMIT = 60
MAXIMUM_STEPS = 12
MAXIMUM_SKILLS = 40
FIND_ATTEMPTS = 4


@dataclass
class Step:
    tool: str
    role: str = ""
    name: str = ""
    keys: list[str] = field(default_factory=list)
    text: str = ""
    button: str = "left"
    count: int = 1
    ask_text: bool = False
    """True when the typed words differ each time, so they are asked for at run time."""

    def shape(self) -> tuple:
        """What makes two runs the same flow: everything except what was typed."""

        return (self.tool, self.role, self.name, tuple(self.keys), self.button, self.count)

    def describe(self) -> str:
        if self.tool == "desktop_click":
            twice = "double-click" if self.count > 1 else "click"
            return f"{twice} {self.role} '{self.name}'"
        if self.tool == "desktop_press_keys":
            return f"press {'+'.join(self.keys)}"
        return "type something you enter" if self.ask_text else f"type '{self.text[:60]}'"


@dataclass
class Skill:
    name: str
    application: str
    steps: list[Step]
    id: str = field(default_factory=lambda: uuid.uuid4().hex)


@dataclass
class Run:
    request: str
    application: str
    steps: list[Step]

    def shape(self) -> tuple:
        return (self.application.casefold(), tuple(step.shape() for step in self.steps))


def step_from_action(
    tool: str, arguments: dict[str, Any], observation: Observation
) -> Step | None:
    """None when an action cannot be repeated reliably, such as a bare-pixel click."""

    if tool == "desktop_click":
        element = safety.target_element(arguments, observation)
        if not element or not element.name:
            return None
        return Step(
            tool,
            role=element.role,
            name=element.name,
            button=str(arguments.get("button", "left")),
            count=int(arguments.get("count", 1)),
        )
    if tool == "desktop_press_keys":
        return Step(tool, keys=[str(key).casefold() for key in arguments.get("keys", [])])
    if tool == "desktop_type_text":
        return Step(tool, text=str(arguments.get("text", ""))[:500])
    return None


class SkillBook:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self.skills: list[Skill] = []
        self.history: list[Run] = []
        self.refused: set[str] = set()
        self._load()

    @classmethod
    def persistent(cls) -> "SkillBook":
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / ".cherry"
        return cls(base / "CHERRY" / "skills.json")

    def record(self, run: Run) -> Skill | None:
        """Remember a finished flow; return a draft skill once it has repeated enough."""

        if not 2 <= len(run.steps) <= MAXIMUM_STEPS:
            return None
        self.history = [*self.history, run][-HISTORY_LIMIT:]
        self.save()
        same = [item for item in self.history if item.shape() == run.shape()]
        if len(same) < REPEATS_BEFORE_OFFER or repr(run.shape()) in self.refused:
            return None
        if any(self._matches(skill, run) for skill in self.skills):
            return None
        steps = []
        for index, step in enumerate(run.steps):
            varied = len({item.steps[index].text for item in same}) > 1
            values = asdict(step)
            values["ask_text"] = varied
            if varied:
                values["text"] = ""
            steps.append(Step(**values))
        return Skill(run.request.strip()[:50] or "My skill", run.application, steps)

    @staticmethod
    def _matches(skill: Skill, run: Run) -> bool:
        return Run("", skill.application, skill.steps).shape() == run.shape()

    def add(self, skill: Skill) -> None:
        self.skills = [item for item in self.skills if item.name != skill.name]
        self.skills = [*self.skills, skill][-MAXIMUM_SKILLS:]
        self.save()

    def refuse(self, skill: Skill) -> None:
        self.refused.add(repr(Run("", skill.application, skill.steps).shape()))
        self.save()

    def remove(self, skill: Skill) -> None:
        self.skills = [item for item in self.skills if item.id != skill.id]
        self.save()

    def named(self, request: str) -> Skill | None:
        """A skill run by name: "run <name>" or just the name."""

        wanted = " ".join(request.casefold().strip(" .!").split())
        wanted = wanted.removeprefix("run ").removeprefix("skill ")
        return next(
            (item for item in self.skills if " ".join(item.name.casefold().split()) == wanted),
            None,
        )

    def _load(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))

            def steps(items: list) -> list[Step]:
                return [Step(**item) for item in items]

            self.skills = [
                Skill(item["name"], item["application"], steps(item["steps"]), item["id"])
                for item in data.get("skills", [])
            ]
            self.history = [
                Run(item["request"], item["application"], steps(item["steps"]))
                for item in data.get("history", [])
            ]
            self.refused = set(data.get("refused", []))
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            self.skills, self.history, self.refused = [], [], set()

    def save(self) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            payload = {
                "skills": [asdict(item) for item in self.skills],
                "history": [asdict(item) for item in self.history],
                "refused": sorted(self.refused),
            }
            temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False), "utf-8")
            temporary.replace(self.path)
        except OSError:
            pass


class SkillStopped(RuntimeError):
    pass


def _locate(
    skill: Skill,
    step: Step,
    text: str,
    desktop: DesktopEnvironment,
    stopped: Callable[[], bool],
    include_pointer: bool,
) -> tuple[Observation, dict[str, Any]]:
    """The screen as it is now, and the step's arguments aimed at it."""

    for _attempt in range(FIND_ATTEMPTS):
        if stopped():
            raise SkillStopped("you pressed Stop")
        reason = desktop.takeover_reason(include_pointer=include_pointer)
        if reason:
            raise SkillStopped(reason)
        observation = desktop.observe()
        desktop.arm_takeover()
        include_pointer = False
        if observation.application.casefold() != skill.application.casefold():
            raise SkillStopped(f"bring {skill.application} to the front first")
        if step.tool == "desktop_press_keys":
            return observation, {"keys": step.keys}
        if step.tool == "desktop_type_text":
            return observation, {"text": text}
        for element in observation.elements:
            if element.role == step.role and element.name == step.name:
                return observation, {
                    "element_id": element.id,
                    "button": step.button,
                    "count": step.count,
                }
        desktop.settle()  # the menu or dialog may still be opening
    raise SkillStopped(f"I could not find {step.role} '{step.name}' on this screen")


def replay(
    skill: Skill,
    desktop: DesktopEnvironment,
    texts: dict[int, str],
    *,
    confirm: Callable[[str, str], bool],
    stopped: Callable[[], bool] = lambda: False,
    progress: Callable[[str], None] = lambda _message: None,
) -> int:
    """Carry out a skill's steps, checking the screen before each. No model is used.

    `confirm(description, reason)` is asked before any step that may delete, send or
    spend. Returns the number of steps done; raises SkillStopped with why it ended.
    """

    desktop.arm_takeover()
    for number, step in enumerate(skill.steps, 1):
        text = texts.get(number, step.text) if step.ask_text else step.text
        observation, arguments = _locate(skill, step, text, desktop, stopped, number > 1)
        risk = safety.assess(step.tool, arguments, observation)
        if risk:
            description = desktop_tools.describe_action(step.tool, arguments, observation)
            approved = safety.signature(step.tool, arguments, observation)
            if not confirm(description, risk.reason):
                raise SkillStopped("you refused a step")
            # The question took focus: look again and act only on the same target.
            desktop.arm_takeover()
            desktop.settle(0.3)
            observation, arguments = _locate(skill, step, text, desktop, stopped, False)
            if safety.signature(step.tool, arguments, observation) != approved:
                raise SkillStopped("the screen changed after you approved the step")
        progress(f"Step {number} of {len(skill.steps)}: {step.describe()}")
        desktop_tools.run_desktop_tool(desktop, step.tool, arguments, observation)
        desktop.arm_takeover()
        desktop.settle()
    return len(skill.steps)
