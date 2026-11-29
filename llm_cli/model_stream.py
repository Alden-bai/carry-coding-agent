"""Protocol-level model stream events produced by the LLM client."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class ModelResponseStarted:
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ModelTextDelta:
    text: str


@dataclass(frozen=True, slots=True)
class ModelToolCallDelta:
    delta: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ModelResponseCompleted:
    is_complete: bool
    stop_reason: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


ModelStreamEvent = (
    ModelResponseStarted | ModelTextDelta | ModelToolCallDelta | ModelResponseCompleted
)
