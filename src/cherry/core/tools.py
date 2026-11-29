from dataclasses import dataclass, field
from typing import Any

from cherry.core.models import InteractionMode, ToolRisk


@dataclass(frozen=True, slots=True)
class ToolDefinition:
    name: str
    description: str
    input_schema: dict[str, Any]
    risk: ToolRisk
    source: str
    original_name: str | None = None
    trusted: bool = False


@dataclass(frozen=True, slots=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ToolCallResult:
    call_id: str
    name: str
    output: str
    is_error: bool = False


@dataclass(frozen=True, slots=True)
class ModelTurn:
    text: str = ""
    tool_calls: tuple[ToolCall, ...] = ()


@dataclass(frozen=True, slots=True)
class ToolExecutionRecord:
    name: str
    arguments: dict[str, Any]
    output: str
    blocked: bool = False


@dataclass(frozen=True, slots=True)
class AgentResult:
    text: str
    executions: tuple[ToolExecutionRecord, ...] = field(default_factory=tuple)
    turns: int = 1
    effective_mode: InteractionMode = InteractionMode.EXPLAIN
