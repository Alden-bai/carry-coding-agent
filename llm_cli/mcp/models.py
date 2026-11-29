"""Immutable MCP data models."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


@dataclass(frozen=True, slots=True)
class MCPImplementationInfo:
    name: str
    version: str = ""


@dataclass(frozen=True, slots=True)
class MCPCapabilities:
    raw: dict[str, Any] = field(default_factory=dict, repr=False)


@dataclass(frozen=True, slots=True)
class MCPToolDefinition:
    name: str
    description: str
    input_schema: dict[str, Any]
    annotations: dict[str, Any] = field(default_factory=dict, repr=False)


@dataclass(frozen=True, slots=True)
class MCPContent:
    type: str
    text: str = ""
    data: Any | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class MCPToolCallResult:
    content: tuple[MCPContent, ...]
    is_error: bool = False
    structured_content: Any | None = field(default=None, repr=False)
    truncated: bool = False

    def to_text(self) -> str:
        parts = [item.text for item in self.content if item.text]
        if self.structured_content is not None:
            import json

            parts.append(json.dumps(self.structured_content, ensure_ascii=False, sort_keys=True))
        return "\n".join(parts)


class MCPClientState(StrEnum):
    CREATED = "created"
    CONNECTING = "connecting"
    INITIALIZING = "initializing"
    READY = "ready"
    CLOSING = "closing"
    CLOSED = "closed"
    FAILED = "failed"


class MCPServerState(StrEnum):
    DISABLED = "disabled"
    CONNECTING = "connecting"
    READY = "ready"
    FAILED = "failed"
    CLOSED = "closed"
