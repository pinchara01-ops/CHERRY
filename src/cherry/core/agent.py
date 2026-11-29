import json
from collections.abc import Callable, Sequence
from typing import Any, Protocol

from cherry.core.models import InteractionMode, PolicyDecision, ToolRisk
from cherry.core.policy import ToolPolicyContext, evaluate_tool_policy
from cherry.core.tools import (
    AgentResult,
    ModelTurn,
    ToolCallResult,
    ToolDefinition,
    ToolExecutionRecord,
)


class ModelSession(Protocol):
    async def start(
        self,
        system_prompt: str,
        user_prompt: str,
        tools: Sequence[ToolDefinition],
        screen_image: str | None = None,
    ) -> ModelTurn: ...

    async def continue_with_results(
        self,
        results: Sequence[ToolCallResult],
        tools: Sequence[ToolDefinition],
    ) -> ModelTurn: ...


class ToolExecutor(Protocol):
    async def execute(self, tool: ToolDefinition, arguments: dict[str, Any]) -> str: ...


ApprovalCallback = Callable[[ToolDefinition, dict[str, Any]], bool]
ProgressCallback = Callable[[str], None]


class AgentRunner:
    def __init__(
        self,
        model_session: ModelSession,
        tool_executor: ToolExecutor,
        mode: InteractionMode,
        approval_callback: ApprovalCallback | None = None,
        progress_callback: ProgressCallback | None = None,
        max_turns: int = 8,
    ) -> None:
        self.model_session = model_session
        self.tool_executor = tool_executor
        self.mode = mode
        self.approval_callback = approval_callback or (lambda _tool, _arguments: False)
        self.progress_callback = progress_callback or (lambda _message: None)
        self.max_turns = max_turns

    async def run(
        self,
        user_prompt: str,
        tools: Sequence[ToolDefinition],
        active_application: str,
        active_window_title: str,
        active_window_bounds: tuple[int, int, int, int] | None = None,
        screen_image: str | None = None,
    ) -> AgentResult:
        catalog = {tool.name: tool for tool in tools}
        system_prompt = self._system_prompt(
            active_application,
            active_window_title,
            active_window_bounds,
            screen_image is not None,
        )
        self.progress_callback("Asking the model to plan the request...")
        turn = await self.model_session.start(
            system_prompt,
            user_prompt,
            tools,
            screen_image,
        )
        records: list[ToolExecutionRecord] = []
        effective_mode = (
            InteractionMode.EXPLAIN
            if self.mode is InteractionMode.AUTO
            else self.mode
        )

        for turn_number in range(1, self.max_turns + 1):
            if not turn.tool_calls:
                return AgentResult(
                    text=turn.text or "The model completed without a text response.",
                    executions=tuple(records),
                    turns=turn_number,
                    effective_mode=effective_mode,
                )

            results: list[ToolCallResult] = []
            for call in turn.tool_calls:
                tool = catalog.get(call.name)
                if not tool:
                    output = f"Unknown or unavailable tool: {call.name}"
                    results.append(
                        ToolCallResult(call.id, call.name, output, is_error=True)
                    )
                    records.append(
                        ToolExecutionRecord(call.name, call.arguments, output, blocked=True)
                    )
                    continue

                self.progress_callback(f"Model requested {tool.name}...")
                if self.mode is InteractionMode.AUTO:
                    proposed_mode = self._automatic_mode_for_risk(tool.risk)
                    if self._mode_rank(proposed_mode) > self._mode_rank(effective_mode):
                        effective_mode = proposed_mode
                        self.progress_callback(
                            f"Auto selected {effective_mode.value.title()} for this request..."
                        )
                decision = evaluate_tool_policy(
                    ToolPolicyContext(
                        mode=self.mode,
                        risk=tool.risk,
                        server_trusted=tool.trusted,
                    )
                )
                if decision is PolicyDecision.REQUIRE_APPROVAL:
                    approved = self.approval_callback(tool, call.arguments)
                    if approved:
                        decision = evaluate_tool_policy(
                            ToolPolicyContext(
                                mode=self.mode,
                                risk=tool.risk,
                                server_trusted=tool.trusted,
                                approval_granted=True,
                            )
                        )

                if decision is not PolicyDecision.ALLOW:
                    output = self._blocked_message(decision)
                    results.append(
                        ToolCallResult(call.id, call.name, output, is_error=True)
                    )
                    records.append(
                        ToolExecutionRecord(tool.name, call.arguments, output, blocked=True)
                    )
                    continue

                try:
                    output = await self.tool_executor.execute(tool, call.arguments)
                    results.append(ToolCallResult(call.id, call.name, output))
                    records.append(ToolExecutionRecord(tool.name, call.arguments, output))
                except Exception as error:
                    output = f"Tool failed: {str(error) or type(error).__name__}"
                    results.append(
                        ToolCallResult(call.id, call.name, output, is_error=True)
                    )
                    records.append(
                        ToolExecutionRecord(tool.name, call.arguments, output, blocked=True)
                    )

            self.progress_callback("Returning tool results to the model...")
            turn = await self.model_session.continue_with_results(results, tools)

        execution_summary = json.dumps(
            [record.name for record in records], ensure_ascii=False
        )
        raise RuntimeError(
            f"Agent stopped after {self.max_turns} turns. Tools used: {execution_summary}"
        )

    def _system_prompt(
        self,
        application: str,
        title: str,
        bounds: tuple[int, int, int, int] | None,
        has_screenshot: bool,
    ) -> str:
        visual_context = ""
        if has_screenshot and bounds:
            visual_context = (
                f" A screenshot of that window is attached. Its absolute screen bounds are "
                f"left={bounds[0]}, top={bounds[1]}, right={bounds[2]}, bottom={bounds[3]}. "
                "Screenshot pixels are relative to its top-left; translate them to absolute "
                "screen coordinates before using pointer tools."
            )
        elif not has_screenshot:
            visual_context = (
                " No screenshot is available. Do not guess coordinates; explain using known "
                "labels or ask the user for more context."
            )
        mode_instruction = (
            "AUTO mode is selected. Infer the least-powerful interaction needed from the "
            "user's request: explain without tools when possible, use guidance only when the "
            "user asks to point/show where, and perform write actions only when the user "
            "explicitly asks to click, open, type, press, move, or otherwise change the app."
            if self.mode is InteractionMode.AUTO
            else f"The user selected {self.mode.value.upper()} mode."
        )
        return (
            "You are CHERRY, a concise Windows cursor-side assistant. "
            f"The active application is {application!r} and its window title is {title!r}. "
            f"{visual_context} "
            f"{mode_instruction} "
            "If the requested application is not active, first list visible windows and "
            "activate only an exact handle returned by that fresh list. Re-check the active "
            "window after launches, loading transitions, or title changes. "
            "Use tools only when they materially help. Never claim an action succeeded unless "
            "the resulting application state is verified; successful input dispatch alone is "
            "not proof that the requested state changed. In EXPLAIN mode, only inspect and "
            "explain. In GUIDE mode, you may inspect and visually point but must not change "
            "application state. "
            "In ACT mode, you may perform available actions. If a tool is blocked or rejected, "
            "explain that clearly and suggest the required mode or approval. Keep the final "
            "answer short and state what was actually done."
        )

    @staticmethod
    def _automatic_mode_for_risk(risk: ToolRisk) -> InteractionMode:
        if risk is ToolRisk.GUIDE:
            return InteractionMode.GUIDE
        if risk is ToolRisk.READ:
            return InteractionMode.EXPLAIN
        return InteractionMode.ACT

    @staticmethod
    def _mode_rank(mode: InteractionMode) -> int:
        return {
            InteractionMode.AUTO: 0,
            InteractionMode.EXPLAIN: 0,
            InteractionMode.GUIDE: 1,
            InteractionMode.ACT: 2,
        }[mode]

    @staticmethod
    def _blocked_message(decision: PolicyDecision) -> str:
        messages = {
            PolicyDecision.REQUIRE_GUIDE_MODE: (
                "Blocked by CHERRY: switch to Guide or Act mode for visual guidance."
            ),
            PolicyDecision.REQUIRE_ACT_MODE: (
                "Blocked by CHERRY: switch to Act mode to change application state."
            ),
            PolicyDecision.REQUIRE_APPROVAL: "Blocked by CHERRY: the user rejected approval.",
            PolicyDecision.DENY: "Blocked by CHERRY: this capability is disabled by policy.",
        }
        return messages.get(decision, "Blocked by CHERRY policy.")
