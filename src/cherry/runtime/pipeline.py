"""One loop for explaining, guiding and acting.

observe -> context -> model -> respond -> (act once, observe again) -> remember
"""

import asyncio
import threading
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

from cherry.core.board import Board
from cherry.core.models import PolicyDecision, ScreenPermission, ToolRisk
from cherry.core.observation import Observation, Rect
from cherry.core.policy import ToolPolicyContext, evaluate_tool_policy
from cherry.core.shapes import Shape, ShapeKind
from cherry.core.tools import (
    ModelTurn,
    ToolCall,
    ToolCallResult,
    ToolDefinition,
    ToolExecutionRecord,
)
from cherry.desktop.environment import DesktopEnvironment
from cherry.runtime import attachments, desktop_tools, safety, skills
from cherry.runtime.context import system_prompt, user_message
from cherry.runtime.drawing import highlight, resolve_shapes
from cherry.runtime.memory import Exchange, Memory, TaskState, TaskStatus
from cherry.runtime.notes import user_asked_for_note
from cherry.runtime.reply import PointRequest, parse_reply, user_asked_to_remember

MAXIMUM_STEPS = 12
STOP_POLL_SECONDS = 0.1
STOPPED = "you pressed Stop"
SKIPPED = (
    "Skipped: one action per step. Check the new observation, then request it again if it "
    "is still needed."
)
NOT_ALLOWED = (
    "Not allowed: the user declined or CHERRY's policy blocks this. Do not retry; guide the "
    "user instead."
)
DECLINED_ONE = (
    "The user refused this action. Do not retry it or reach the same result another way; "
    "tell them what you did and did not do."
)
REOPEN = (
    "The user approved this one action, but the screen changed while asking, so nothing was "
    "done. Check the new observation, bring the target back and request exactly the same "
    "action again."
)


class ModelSession(Protocol):
    async def start(
        self,
        system_prompt: str,
        user_prompt: str,
        tools: Sequence[ToolDefinition],
        screen_image: str | None = None,
        history: Sequence[tuple[str, str]] = (),
    ) -> ModelTurn: ...

    async def continue_with_results(
        self,
        results: Sequence[ToolCallResult],
        tools: Sequence[ToolDefinition],
        follow_up: str = "",
        screen_image: str | None = None,
    ) -> ModelTurn: ...


class ToolExecutor(Protocol):
    """Runs everything that is not a screen action, such as MCP tools."""

    async def execute(self, tool: ToolDefinition, arguments: dict[str, Any]) -> str: ...


@dataclass(frozen=True, slots=True)
class ToolSet:
    tools: tuple[ToolDefinition, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ConsentRequest:
    tool: ToolDefinition
    arguments: dict[str, Any]
    description: str
    goal: str
    request: str
    covers_task: bool
    """True when one yes covers every screen action in this task."""
    reason: str = ""
    """Why this action needs its own yes, when it may delete, send or spend."""


class TurnStatus(StrEnum):
    ANSWERED = "answered"
    PAUSED = "paused"
    STEP_LIMIT = "step_limit"


@dataclass(frozen=True, slots=True)
class ScreenPoint:
    x: int
    y: int
    label: str
    window_handle: int


@dataclass(frozen=True, slots=True)
class TurnResult:
    text: str
    status: TurnStatus = TurnStatus.ANSWERED
    point: ScreenPoint | None = None
    executions: tuple[ToolExecutionRecord, ...] = ()
    steps: int = 0
    task_done: bool = False
    warnings: tuple[str, ...] = ()
    shapes: tuple[Shape, ...] = ()
    area: Rect | None = None
    """The observed window the shapes were drawn against."""
    window_handle: int | None = None
    board: Board | None = None
    stickies: tuple[tuple[str, float | None], ...] = ()
    flow: skills.Run | None = None
    """The screen actions of a finished task, if every one of them could be repeated."""
    screen_image: str | None = None
    """The screenshot the shapes were drawn against, for sharing."""


ToolProvider = Callable[[str], Awaitable[ToolSet]]
ConsentCallback = Callable[[ConsentRequest], bool]
ProgressCallback = Callable[[str], None]


async def _no_tools(_application: str) -> ToolSet:
    return ToolSet()


class _Paused(Exception):
    """The user took control back."""


class _Records(list):
    """The turn's executed and refused calls, announced as each one happens."""

    def __init__(self, announce: Callable[[ToolExecutionRecord], None]) -> None:
        super().__init__()
        self.announce = announce

    def append(self, record: ToolExecutionRecord) -> None:
        super().append(record)
        self.announce(record)


class TurnPipeline:
    def __init__(
        self,
        session_factory: Callable[[], ModelSession],
        desktop: DesktopEnvironment,
        memory: Memory,
        *,
        tool_provider: ToolProvider = _no_tools,
        tool_executor: ToolExecutor | None = None,
        consent: ConsentCallback = lambda _request: False,
        progress: ProgressCallback = lambda _message: None,
        screen_permission: ScreenPermission = ScreenPermission.ASK,
        maximum_steps: int = MAXIMUM_STEPS,
        stop_requested: threading.Event | None = None,
        style: str = "",
        on_tool: Callable[[ToolExecutionRecord], None] = lambda _record: None,
    ) -> None:
        self.on_tool = on_tool
        self.session_factory = session_factory
        self.desktop = desktop
        self.memory = memory
        self.tool_provider = tool_provider
        self.tool_executor = tool_executor
        self.consent = consent
        self.progress = progress
        self.screen_permission = screen_permission
        self.maximum_steps = maximum_steps
        self.stop_requested = stop_requested or threading.Event()
        self.style = style

    async def run(
        self,
        request: str,
        attached: Sequence[attachments.Attachment] = (),
        images: Sequence[str] = (),
    ) -> TurnResult:
        """Run one turn. Setting `stop_requested` from any thread ends it promptly."""

        self._attached = tuple(attached)
        self._pointer_warned = False
        self._images = tuple(images)
        turn = asyncio.create_task(self._turn(request))
        while not turn.done():
            await asyncio.wait({turn}, timeout=STOP_POLL_SECONDS)
            if self.stop_requested.is_set() and not turn.done():
                # Interrupts a slow model or connector call, not just the next step.
                turn.cancel()
                await asyncio.wait({turn})
        return turn.result()

    async def _turn(self, request: str) -> TurnResult:
        task = self.memory.begin_turn(request)
        # Single risky actions the user approved but which could not run yet.
        self._approved: set[tuple] = set()
        records: list[ToolExecutionRecord] = _Records(self.on_tool)
        # Repeatable steps; None once something cannot be replayed.
        self._steps: list[skills.Step] | None = []
        self._flow_application = ""
        self._references: list[str] = []
        warnings: tuple[str, ...] = ()
        steps = 0
        try:
            self._check_stop(include_pointer=False)
            self.progress("Looking at the screen...")
            observation = await asyncio.to_thread(self.desktop.observe)
            external = await self.tool_provider(observation.application)
            warnings = external.warnings
            tools = [
                *desktop_tools.desktop_tool_definitions(self.screen_permission),
                *external.tools,
            ]
            catalog = {tool.name: tool for tool in tools}
            session = self.session_factory()
            self.desktop.arm_takeover()
            self.progress("Thinking...")
            turn = await session.start(
                system_prompt(self.screen_permission, self.style),
                user_message(
                    task,
                    observation,
                    request,
                    self.memory.recall(),
                    attachments.describe(self._attached),
                ),
                tools,
                observation.image,
                self.memory.history(),
                **({"references": self._images} if self._images else {}),
            )
            while turn.tool_calls:
                if steps >= self.maximum_steps:
                    return self._stop(
                        request,
                        TurnStatus.STEP_LIMIT,
                        f"I stopped after {steps} steps. Say continue to keep going.",
                        records,
                        steps,
                        warnings,
                    )
                steps += 1
                results = await self._step(
                    request, task, turn, catalog, observation, records
                )
                await asyncio.to_thread(self.desktop.settle)
                self._check_stop(include_pointer=False)
                observation = await asyncio.to_thread(self.desktop.observe)
                self.desktop.arm_takeover()
                self.progress(f"Step {steps}: checking the result...")
                follow_up = f"{task.describe()}\n\n{observation.describe()}"
                extra = {}
                if self._references:
                    extra["references"] = tuple(self._references)
                    follow_up += "\nThe other window you asked to see is pictured last."
                    self._references = []
                turn = await session.continue_with_results(
                    results,
                    tools,
                    follow_up,
                    observation.image,
                    **extra,
                )
        except _Paused as pause:
            return self._pause(request, str(pause), records, steps, warnings)
        except asyncio.CancelledError:
            if not self.stop_requested.is_set():
                raise
            return self._pause(request, STOPPED, records, steps, warnings)
        except Exception as error:
            # Keep continuity: the next turn should know this one did not finish.
            task.status = TaskStatus.PAUSED
            self._remember(request, f"(stopped by an error: {error})", records, None)
            raise
        if self.stop_requested.is_set():
            return self._pause(request, STOPPED, records, steps, warnings)
        return self._answer(request, turn.text, observation, records, steps, warnings)

    def _pause(
        self,
        request: str,
        reason: str,
        records: list[ToolExecutionRecord],
        steps: int,
        warnings: tuple[str, ...],
    ) -> TurnResult:
        if self.memory.task:
            self.memory.task.screen_consent = None
        return self._stop(
            request,
            TurnStatus.PAUSED,
            f"Paused because {reason}. Say continue when you want me to carry on.",
            records,
            steps,
            warnings,
        )

    def _check_stop(self, *, include_pointer: bool) -> None:
        if self.stop_requested.is_set():
            raise _Paused(STOPPED)
        reason = self.desktop.takeover_reason(include_pointer=include_pointer)
        if reason:
            raise _Paused(reason)

    async def _step(
        self,
        request: str,
        task: TaskState,
        turn: ModelTurn,
        catalog: dict[str, ToolDefinition],
        observation: Observation,
        records: list[ToolExecutionRecord],
    ) -> list[ToolCallResult]:
        """Run one model step: any number of reads, at most one state-changing action."""

        results: list[ToolCallResult] = []
        acted = False
        for call in turn.tool_calls:
            self._check_stop(include_pointer=False)
            tool = catalog.get(call.name)
            if not tool:
                reason = f"Unknown or unavailable tool: {call.name}"
                results.append(self._refuse(records, call, reason))
                continue
            if acted:
                results.append(self._refuse(records, call, SKIPPED))
                continue
            risk = (
                safety.assess(tool.name, call.arguments, observation)
                if tool.source == desktop_tools.SOURCE
                else None
            )
            if risk and self.screen_permission is ScreenPermission.ASK:
                allowed, asked, refusal = await self._confirm(
                    request, task, tool, call, observation, risk
                )
            else:
                allowed, asked = self._authorize(request, task, tool, call, observation)
                refusal = NOT_ALLOWED
            if not allowed:
                results.append(self._refuse(records, call, refusal))
                # Later calls in this reply assumed this one would happen.
                acted = acted or refusal == REOPEN
                continue
            changes_state = tool.risk is not ToolRisk.READ
            if changes_state and tool.source == desktop_tools.SOURCE:
                if asked:
                    # Answering the consent question moved the mouse.
                    self.desktop.arm_takeover()
                self._check_stop(include_pointer=True)
            # Stop may have been pressed while a consent question was open.
            self._check_stop(include_pointer=False)
            result, record = await self._execute(tool, call, observation)
            self._note_step(tool, call, observation, result)
            results.append(result)
            records.append(record)
            if changes_state and tool.source != desktop_tools.WINDOWS_SOURCE:
                acted = True
                if not result.is_error:
                    task.last_action = desktop_tools.describe_action(
                        tool.name, call.arguments, observation
                    )
                    task.expected_result = call.arguments.get("expect")
                # CHERRY itself just moved the pointer.
                self.desktop.arm_takeover()
        return results

    def _note_step(
        self,
        tool: ToolDefinition,
        call: ToolCall,
        observation: Observation,
        result: ToolCallResult,
    ) -> None:
        if self._steps is None or tool.risk is ToolRisk.READ:
            return
        if result.is_error:
            return  # a failed try is not part of the flow
        step = (
            skills.step_from_action(tool.name, call.arguments, observation)
            if tool.source == desktop_tools.SOURCE
            else None
        )
        application = observation.application
        if step is None or (self._steps and application != self._flow_application):
            self._steps = None
            return
        self._flow_application = application
        self._steps.append(step)

    async def _confirm(
        self,
        request: str,
        task: TaskState,
        tool: ToolDefinition,
        call: ToolCall,
        observation: Observation,
        risk: safety.Sensitivity,
    ) -> tuple[bool, bool, str]:
        """One yes for one risky action. Returns (allowed, asked now, refusal)."""

        key = safety.signature(tool.name, call.arguments, observation)
        if key in self._approved:
            self._approved.discard(key)
            return True, False, ""
        if task.screen_consent is False:
            return False, False, NOT_ALLOWED
        approved = self.consent(
            ConsentRequest(
                tool,
                call.arguments,
                desktop_tools.describe_action(tool.name, call.arguments, observation),
                task.goal,
                request,
                covers_task=False,
                reason=risk.reason,
            )
        )
        decision = evaluate_tool_policy(
            ToolPolicyContext(
                risk=risk.risk,
                approval_granted=approved,
                screen_action=True,
                screen_permission=self.screen_permission,
            )
        )
        if decision is not PolicyDecision.ALLOW:
            return False, True, DECLINED_ONE
        # The question took focus, which closes menus: act only on an unchanged target.
        self.desktop.arm_takeover()
        await asyncio.to_thread(self.desktop.settle, 0.3)
        current = await asyncio.to_thread(self.desktop.observe)
        if not safety.unchanged(tool.name, call.arguments, observation, current):
            self._approved.add(key)
            return False, True, REOPEN
        return True, True, ""

    def _authorize(
        self,
        request: str,
        task: TaskState,
        tool: ToolDefinition,
        call: ToolCall,
        observation: Observation,
    ) -> tuple[bool, bool]:
        """Return (allowed, whether the user was asked just now)."""

        screen_action = tool.source == desktop_tools.SOURCE

        def decide(approved: bool) -> PolicyDecision:
            return evaluate_tool_policy(
                ToolPolicyContext(
                    risk=tool.risk,
                    server_trusted=tool.trusted,
                    approval_granted=approved,
                    screen_action=screen_action,
                    screen_permission=self.screen_permission,
                )
            )

        decision = decide(screen_action and task.screen_consent is True)
        if decision is not PolicyDecision.REQUIRE_APPROVAL:
            return decision is PolicyDecision.ALLOW, False
        if screen_action and task.screen_consent is False:
            return False, False
        approved = self.consent(
            ConsentRequest(
                tool,
                call.arguments,
                desktop_tools.describe_action(tool.name, call.arguments, observation),
                task.goal,
                request,
                covers_task=screen_action,
            )
        )
        if screen_action:
            task.screen_consent = approved
        return decide(approved) is PolicyDecision.ALLOW, True

    async def _execute(
        self, tool: ToolDefinition, call: ToolCall, observation: Observation
    ) -> tuple[ToolCallResult, ToolExecutionRecord]:
        description = desktop_tools.describe_action(tool.name, call.arguments, observation)
        self.progress(f"Running {description}...")
        failed = False
        started = time.perf_counter()
        try:
            if tool.source == desktop_tools.WINDOWS_SOURCE:
                seen = await asyncio.to_thread(
                    self.desktop.look_at_window, int(call.arguments["window_handle"])
                )
                if seen.image:
                    self._references.append(seen.image)
                output = seen.describe().replace("CURRENT SCREEN", "OTHER WINDOW", 1)
            elif tool.source == desktop_tools.SOURCE:
                output = await asyncio.to_thread(
                    desktop_tools.run_desktop_tool,
                    self.desktop,
                    tool.name,
                    call.arguments,
                    observation,
                )
            elif self.tool_executor:
                output = await self.tool_executor.execute(tool, call.arguments)
            else:
                raise RuntimeError("No executor is configured for this tool.")
        except Exception as error:
            failed = True
            output = f"Tool failed: {str(error) or type(error).__name__}"
        return (
            ToolCallResult(call.id, call.name, output, is_error=failed),
            ToolExecutionRecord(
                call.name,
                call.arguments,
                output,
                blocked=failed,
                failed=failed,
                milliseconds=(time.perf_counter() - started) * 1000,
            ),
        )

    @staticmethod
    def _refuse(
        records: list[ToolExecutionRecord], call: ToolCall, reason: str
    ) -> ToolCallResult:
        records.append(ToolExecutionRecord(call.name, call.arguments, reason, blocked=True))
        return ToolCallResult(call.id, call.name, reason, is_error=True)

    def _answer(
        self,
        request: str,
        text: str,
        observation: Observation,
        records: list[ToolExecutionRecord],
        steps: int,
        warnings: tuple[str, ...],
    ) -> TurnResult:
        reply = parse_reply(text)
        if reply.goal:
            self.memory.set_goal(reply.goal)
        if reply.task_done and self.memory.task:
            self.memory.task.status = TaskStatus.DONE
        shapes, unplaced = resolve_shapes(observation, reply.drawings)
        if unplaced:
            self.progress(f"Could not place {unplaced} drawing(s).")
        if reply.board_failed:
            self.progress("Could not draw that diagram.")
        self._demonstrate(shapes, observation)
        point = self._place_pointer(reply.point, observation)
        saved = reply.notes if user_asked_to_remember(request) else ()
        stickies = reply.stickies if user_asked_for_note(request) else ()
        for note in saved:
            self.memory.add_note(note)
        answer = reply.text or (point.label if point else "The model returned no text.")
        self._remember(
            request,
            answer,
            records,
            point.label if point else None,
            [shape.label or shape.kind.value for shape in shapes],
            reply.board.summary() if reply.board else None,
        )
        # Show, don't just tell: whatever is pointed at is also marked.
        if point and not shapes:
            shapes = (highlight(observation, reply.point.element_id, (point.x, point.y)),)
        if saved:
            # Shown to the user, so nothing is remembered behind their back.
            answer = f"{answer}\n(Saved to memory: {'; '.join(saved)})"
        return TurnResult(
            answer,
            TurnStatus.ANSWERED,
            point,
            tuple(records),
            steps,
            reply.task_done,
            warnings,
            shapes,
            observation.bounds if shapes or point else None,
            observation.window_handle,
            reply.board,
            stickies,
            skills.Run(request, self._flow_application, list(self._steps))
            if self._steps and reply.task_done
            else None,
            observation.image if shapes or point else None,
        )

    def _demonstrate(self, shapes: tuple[Shape, ...], observation: Observation) -> None:
        """Trace the first arrow with the pointer, to show a move. Nothing is pressed.

        The user's own mouse movement or Esc ends the demonstration at once.
        """

        arrow = next(
            (s for s in shapes if s.kind is ShapeKind.ARROW and s.start and s.end), None
        )
        if not arrow or observation.window_handle is None:
            return
        if not self.desktop.ensure_foreground(observation.window_handle):
            return
        self.progress("Watch the pointer...")
        self.desktop.arm_takeover()
        for number, spot in enumerate((arrow.start, arrow.end, arrow.start, arrow.end)):
            if self.stop_requested.is_set() or self.desktop.takeover_reason(
                include_pointer=number > 0
            ):
                return
            if not self._move(*spot):
                return
            self.desktop.arm_takeover()
            self.desktop.settle(0.45)

    def _move(self, x: int, y: int) -> bool:
        """Move the real pointer. If Windows refuses, the marks on screen still show it."""

        try:
            self.desktop.move_pointer(x, y)
        except (OSError, RuntimeError):
            if not self._pointer_warned:
                self._pointer_warned = True
                self.progress("Windows would not let CHERRY move the pointer; look for the mark.")
            return False
        return True

    def _place_pointer(
        self, requested: PointRequest | None, observation: Observation
    ) -> ScreenPoint | None:
        if not requested or observation.window_handle is None:
            return None
        try:
            x, y = desktop_tools.resolve_position(
                observation, requested.element_id, requested.x, requested.y
            )
        except ValueError as error:
            self.progress(f"Could not point: {error}")
            return None
        # Never drag the pointer over a different app the user has switched to.
        if self.desktop.ensure_foreground(observation.window_handle):
            self._move(x, y)
        return ScreenPoint(x, y, requested.label or "Here", observation.window_handle)

    def _stop(
        self,
        request: str,
        status: TurnStatus,
        text: str,
        records: list[ToolExecutionRecord],
        steps: int,
        warnings: tuple[str, ...],
    ) -> TurnResult:
        if self.memory.task:
            self.memory.task.status = TaskStatus.PAUSED
        self._remember(request, text, records, None)
        return TurnResult(text, status, None, tuple(records), steps, False, warnings)

    def _remember(
        self,
        request: str,
        answer: str,
        records: list[ToolExecutionRecord],
        pointed_at: str | None,
        drew: list[str] | None = None,
        board: str | None = None,
    ) -> None:
        notes = []
        if self._attached:
            notes.append(f"attached: {', '.join(item.name for item in self._attached)}")
        done = [record.name for record in records if not record.blocked]
        if done:
            notes.append(f"tools used: {', '.join(done)}")
        if pointed_at:
            notes.append(f"pointed at: {pointed_at}")
        if drew:
            notes.append(f"drew on: {', '.join(drew)}")
        if board:
            notes.append(f"whiteboard: {board}")
        # The note sits on the user's side: models copy whatever past replies contain.
        note = f"\n[What CHERRY did then: {'; '.join(notes)}]" if notes else ""
        self.memory.remember(Exchange(f"{request}{note}", answer))
