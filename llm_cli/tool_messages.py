"""Tool result message construction and protocol conversion."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from llm_cli.permissions.models import PermissionResult
from llm_cli.permissions.sensitive_paths import redact_sensitive_text
from llm_cli.tools.result import ToolResult


@dataclass(frozen=True, slots=True)
class ToolResultMessage:
    tool_call_id: str
    content: str
    is_error: bool

    def to_api_message(self) -> dict[str, str]:
        """Convert to OpenAI Chat Completions tool response message."""
        return {
            "role": "tool",
            "tool_call_id": self.tool_call_id,
            "content": self.content,
        }


def build_tool_result_message(tool_call_id: str, result: ToolResult) -> ToolResultMessage:
    payload: dict[str, Any] = {
        "success": result.success,
        "output": result.output,
        "error": result.error,
        "exit_code": result.exit_code,
        "duration_ms": result.duration_ms,
        "truncated": result.truncated,
        "metadata": result.metadata,
    }
    payload = redact_sensitive_text(payload)  # type: ignore[assignment]
    return ToolResultMessage(
        tool_call_id=tool_call_id,
        content=json.dumps(payload, ensure_ascii=False),
        is_error=not result.success,
    )


def build_permission_denied_result(tool_name: str, permission: PermissionResult) -> ToolResult:
    return ToolResult.fail(
        tool_name,
        permission.reason,
        metadata={
            "error_code": "permission_denied",
            "reason_code": permission.reason_code,
            "matched_rule_id": permission.matched_rule_id,
            "risk_level": permission.risk_level,
            "details": list(permission.details),
        },
    )


def to_openai_tools(tool_definitions: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Convert internal tool definitions to OpenAI-compatible request format."""
    if not tool_definitions:
        return []
    return [
        {
            "type": "function",
            "function": {
                "name": definition["name"],
                "description": definition["description"],
                "parameters": definition["input_schema"],
            },
        }
        for definition in tool_definitions
    ]
