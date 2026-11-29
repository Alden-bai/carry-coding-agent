"""Structured tool execution results."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class ToolResult:
    """Serializable result returned by every tool."""

    tool_name: str
    success: bool
    output: str = ""
    error: str | None = None
    exit_code: int | None = None
    duration_ms: int | None = None
    truncated: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.output, str):
            raise TypeError("ToolResult output must be a string.")
        if not self.success and not self.error:
            raise ValueError("Failed ToolResult must include an error message.")

    @classmethod
    def ok(
        cls,
        tool_name: str,
        output: str = "",
        *,
        duration_ms: int | None = None,
        truncated: bool = False,
        metadata: dict[str, Any] | None = None,
        exit_code: int | None = None,
    ) -> "ToolResult":
        return cls(
            tool_name=tool_name,
            success=True,
            output=output,
            exit_code=exit_code,
            duration_ms=duration_ms,
            truncated=truncated,
            metadata=metadata or {},
        )

    @classmethod
    def fail(
        cls,
        tool_name: str,
        error: str,
        *,
        output: str = "",
        duration_ms: int | None = None,
        truncated: bool = False,
        metadata: dict[str, Any] | None = None,
        exit_code: int | None = None,
    ) -> "ToolResult":
        return cls(
            tool_name=tool_name,
            success=False,
            output=output,
            error=error,
            exit_code=exit_code,
            duration_ms=duration_ms,
            truncated=truncated,
            metadata=metadata or {},
        )

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable representation."""
        return {
            "tool_name": self.tool_name,
            "success": self.success,
            "output": self.output,
            "error": self.error,
            "exit_code": self.exit_code,
            "duration_ms": self.duration_ms,
            "truncated": self.truncated,
            "metadata": self.metadata,
        }
