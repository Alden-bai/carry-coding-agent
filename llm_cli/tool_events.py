"""OpenAI-compatible streaming tool event parsing."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

MAX_ARGUMENT_BUFFER_CHARS = 200_000


@dataclass(frozen=True, slots=True)
class ToolUseStart:
    call_id: str
    name: str


@dataclass(frozen=True, slots=True)
class ToolUseDelta:
    call_id: str
    json_fragment: str


@dataclass(frozen=True, slots=True)
class ToolUseComplete:
    call_id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ToolUseParseError:
    call_id: str
    name: str
    error: str


ToolStreamEvent = ToolUseStart | ToolUseDelta | ToolUseComplete | ToolUseParseError


@dataclass(slots=True)
class _ToolBuffer:
    call_id: str
    name: str
    fragments: list[str]
    completed: bool = False


class ToolCallStreamParser:
    """Buffer OpenAI-compatible tool call deltas by call ID."""

    def __init__(self, *, max_buffer_chars: int = MAX_ARGUMENT_BUFFER_CHARS) -> None:
        self._max_buffer_chars = max_buffer_chars
        self._buffers_by_index: dict[int, _ToolBuffer] = {}
        self._buffers_by_id: dict[str, _ToolBuffer] = {}
        self.completed: list[ToolUseComplete] = []
        self.errors: list[ToolUseParseError] = []
        self.events: list[ToolStreamEvent] = []

    def process_delta(self, delta: dict[str, Any]) -> None:
        for item in delta.get("tool_calls", []) or []:
            if not isinstance(item, dict):
                continue
            index = item.get("index", 0)
            if not isinstance(index, int):
                index = 0
            function = item.get("function") if isinstance(item.get("function"), dict) else {}
            call_id = item.get("id")
            name = function.get("name")
            fragment = function.get("arguments")

            buffer = self._buffers_by_index.get(index)
            if buffer is None:
                if not isinstance(call_id, str) or not isinstance(name, str):
                    continue
                buffer = _ToolBuffer(call_id=call_id, name=name, fragments=[])
                self._buffers_by_index[index] = buffer
                self._buffers_by_id[call_id] = buffer
                self.events.append(ToolUseStart(call_id=call_id, name=name))
            elif isinstance(call_id, str) and call_id != buffer.call_id:
                self._record_error(buffer, "Tool call index changed call_id before completion.")
                continue

            if isinstance(fragment, str):
                self._append_fragment(buffer, fragment)

    def complete_all(self) -> None:
        for buffer in list(self._buffers_by_index.values()):
            self.complete(buffer.call_id)

    def complete(self, call_id: str) -> None:
        buffer = self._buffers_by_id.get(call_id)
        if buffer is None:
            self._record_standalone_error(call_id, "", "Tool call completed without a start event.")
            return
        if buffer.completed:
            self._record_error(buffer, "Tool call completed more than once.")
            return
        buffer.completed = True
        raw_json = "".join(buffer.fragments)
        try:
            arguments = json.loads(raw_json or "{}")
        except json.JSONDecodeError as exc:
            self._record_error(buffer, f"Invalid tool arguments JSON: {exc.msg}")
            return
        if not isinstance(arguments, dict):
            self._record_error(buffer, "Tool arguments JSON must decode to an object.")
            return
        complete = ToolUseComplete(buffer.call_id, buffer.name, arguments)
        self.completed.append(complete)
        self.events.append(complete)

    def finish(self) -> None:
        for buffer in self._buffers_by_index.values():
            if not buffer.completed:
                self._record_error(buffer, "Tool call ended before arguments were completed.")

    def _append_fragment(self, buffer: _ToolBuffer, fragment: str) -> None:
        current = sum(len(part) for part in buffer.fragments)
        if current + len(fragment) > self._max_buffer_chars:
            self._record_error(buffer, "Tool argument buffer exceeded maximum size.")
            buffer.completed = True
            return
        buffer.fragments.append(fragment)
        event = ToolUseDelta(buffer.call_id, fragment)
        self.events.append(event)

    def _record_error(self, buffer: _ToolBuffer, message: str) -> None:
        self._record_standalone_error(buffer.call_id, buffer.name, message)

    def _record_standalone_error(self, call_id: str, name: str, message: str) -> None:
        error = ToolUseParseError(call_id=call_id, name=name, error=message)
        self.errors.append(error)
        self.events.append(error)


def extract_tool_call_end_ids(data: dict[str, Any]) -> list[str]:
    """Return call IDs that should complete for a stream chunk."""
    ids: list[str] = []
    choices = data.get("choices", [])
    if not choices:
        return ids
    for choice in choices:
        if not isinstance(choice, dict):
            continue
        delta = choice.get("delta", {})
        if isinstance(delta, dict):
            for item in delta.get("tool_calls", []) or []:
                if isinstance(item, dict) and isinstance(item.get("id"), str):
                    ids.append(item["id"])
        if choice.get("finish_reason") == "tool_calls":
            ids.append("*")
    return ids
