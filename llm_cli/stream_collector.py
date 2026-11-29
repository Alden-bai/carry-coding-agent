"""Collect model stream events into a complete assistant response."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from llm_cli.model_stream import (
    ModelResponseCompleted,
    ModelStreamEvent,
    ModelTextDelta,
    ModelToolCallDelta,
)
from llm_cli.tool_events import ToolCallStreamParser, ToolUseComplete


class StreamCollectionError(RuntimeError):
    """Raised when streamed response fragments cannot be finalized."""


@dataclass(frozen=True, slots=True)
class CollectedResponse:
    text: str
    tool_calls: list[ToolUseComplete]
    stop_reason: str | None
    metadata: dict[str, Any] = field(default_factory=dict)


class StreamCollector:
    """Accumulate text and tool calls while exposing text deltas immediately."""

    def __init__(self) -> None:
        self._text_parts: list[str] = []
        self._tool_parser = ToolCallStreamParser()
        self._stop_reason: str | None = None
        self._metadata: dict[str, Any] = {}
        self._finalized: CollectedResponse | None = None

    def accept(self, event: ModelStreamEvent) -> list[str]:
        """Accept one model stream event and return any text deltas."""
        if self._finalized is not None:
            raise StreamCollectionError("Cannot accept stream events after finalize.")

        if isinstance(event, ModelTextDelta):
            self._text_parts.append(event.text)
            return [event.text]
        if isinstance(event, ModelToolCallDelta):
            self._tool_parser.process_delta(event.delta)
            return []
        if isinstance(event, ModelResponseCompleted):
            self._stop_reason = event.stop_reason
            self._metadata.update(event.metadata)
            if event.stop_reason == "tool_calls":
                self._tool_parser.complete_all()
            self._metadata["is_complete"] = event.is_complete
            return []
        return []

    def finalize(self) -> CollectedResponse:
        """Return the complete response. Repeated finalize calls are idempotent."""
        if self._finalized is not None:
            return self._finalized

        self._tool_parser.finish()
        if self._tool_parser.errors:
            first = self._tool_parser.errors[0]
            raise StreamCollectionError(
                f"Tool call {first.call_id} could not be parsed: {first.error}"
            )

        self._finalized = CollectedResponse(
            text="".join(self._text_parts),
            tool_calls=list(self._tool_parser.completed),
            stop_reason=self._stop_reason,
            metadata=dict(self._metadata),
        )
        return self._finalized
