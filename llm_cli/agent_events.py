"""Structured events emitted by the Agent and consumed by UI code."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class AgentEvent:
    """Base class for Agent events."""


@dataclass(frozen=True, slots=True)
class AgentStarted(AgentEvent):
    mode: str


@dataclass(frozen=True, slots=True)
class IterationStarted(AgentEvent):
    iteration: int


@dataclass(frozen=True, slots=True)
class IterationCompleted(AgentEvent):
    iteration: int
    duration_ms: int | None = None


@dataclass(frozen=True, slots=True)
class IterationFailed(AgentEvent):
    iteration: int
    message: str
    retryable: bool = True


@dataclass(frozen=True, slots=True)
class AgentCompleted(AgentEvent):
    final_text: str = ""
    stop_reason: str = "completed"
    mode: str = "default"


@dataclass(frozen=True, slots=True)
class AgentStopped(AgentEvent):
    stop_reason: str
    mode: str = "default"


@dataclass(frozen=True, slots=True)
class AgentCancelled(AgentEvent):
    stop_reason: str = "cancelled"
    mode: str = "default"


@dataclass(frozen=True, slots=True)
class AgentFailed(AgentEvent):
    message: str
    stop_reason: str = "fatal_error"
    mode: str = "default"


@dataclass(frozen=True, slots=True)
class ResponseStarted(AgentEvent):
    iteration: int


@dataclass(frozen=True, slots=True)
class TextDelta(AgentEvent):
    iteration: int
    text: str


@dataclass(frozen=True, slots=True)
class ToolCallsDetected(AgentEvent):
    iteration: int
    count: int


@dataclass(frozen=True, slots=True)
class PermissionRequested(AgentEvent):
    request_id: str
    tool_call_id: str
    tool_name: str
    summary: str
    reason: str
    risk_level: str
    arguments_preview: str
    arguments_redacted: dict[str, Any] = field(default_factory=dict)
    source: str = "builtin"
    source_name: str | None = None
    remote_tool_name: str | None = None


@dataclass(frozen=True, slots=True)
class PermissionResolved(AgentEvent):
    request_id: str
    allowed: bool


@dataclass(frozen=True, slots=True)
class ResponseCompleted(AgentEvent):
    iteration: int
    stop_reason: str | None = None
    duration_ms: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ToolBatchStarted(AgentEvent):
    iteration: int
    batch_index: int
    concurrency: str
    call_count: int


@dataclass(frozen=True, slots=True)
class ToolStarted(AgentEvent):
    iteration: int
    batch_index: int
    call_id: str
    tool_name: str
    arguments_summary: str = ""


@dataclass(frozen=True, slots=True)
class ToolCompleted(AgentEvent):
    iteration: int
    batch_index: int
    call_id: str
    tool_name: str
    result_summary: str = ""
    duration_ms: int | None = None


@dataclass(frozen=True, slots=True)
class ToolFailed(AgentEvent):
    iteration: int
    batch_index: int
    call_id: str
    tool_name: str
    result_summary: str = ""
    duration_ms: int | None = None


@dataclass(frozen=True, slots=True)
class ToolBatchCompleted(AgentEvent):
    iteration: int
    batch_index: int
    concurrency: str
    duration_ms: int | None = None


@dataclass(frozen=True, slots=True)
class ModeChanged(AgentEvent):
    mode: str


@dataclass(frozen=True, slots=True)
class PlanGenerated(AgentEvent):
    text: str
