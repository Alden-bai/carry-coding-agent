"""Tests for defense-in-depth output redaction."""

from __future__ import annotations

from llm_cli.tool_messages import build_tool_result_message
from llm_cli.tools.result import ToolResult


def test_tool_result_message_redacts_secret_like_output() -> None:
    result = ToolResult.ok(
        "bash",
        "OPENAI_API_KEY=sk-test\nAuthorization: Bearer abc123\npassword=hunter2",
        metadata={
            "token": "abc123",
            "nested": {
                "private_key": "-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----"
            },
        },
    )

    message = build_tool_result_message("call", result)

    assert "[REDACTED]" in message.content
    assert "sk-test" not in message.content
    assert "Bearer abc123" not in message.content
    assert "hunter2" not in message.content
    assert "BEGIN PRIVATE KEY" not in message.content
