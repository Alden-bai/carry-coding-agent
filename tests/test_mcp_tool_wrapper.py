"""Tests for MCPToolWrapper."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from llm_cli.mcp.models import MCPContent, MCPToolCallResult, MCPToolDefinition
from llm_cli.mcp.tool_wrapper import MCPToolWrapper, normalize_mcp_tool_name


class FakeRuntime:
    def __init__(self, result: MCPToolCallResult | BaseException) -> None:
        self.result = result
        self.submitted: list[Any] = []

    def submit(self, coro, *, timeout=None):  # noqa: ANN001, ANN002
        self.submitted.append((coro, timeout))
        coro.close()
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


class FakeClient:
    async def call_tool(self, name: str, arguments: Mapping[str, Any], *, timeout: float):
        return name, arguments, timeout


def test_normalize_mcp_tool_name() -> None:
    assert normalize_mcp_tool_name("Context-7", "query.docs") == "mcp__context_7__query_docs"


def test_wrapper_maps_success_and_metadata() -> None:
    tool = MCPToolDefinition(
        name="query_docs",
        description="Query docs",
        input_schema={"type": "object", "properties": {}},
    )
    runtime = FakeRuntime(MCPToolCallResult((MCPContent("text", "docs"),)))
    wrapper = MCPToolWrapper(
        server_name="context7",
        tool=tool,
        client=FakeClient(),  # type: ignore[arg-type]
        runtime=runtime,  # type: ignore[arg-type]
        request_timeout_seconds=10,
    )

    result = wrapper.execute({})

    assert result.success
    assert result.output == "docs"
    assert result.metadata == {
        "source": "mcp",
        "server": "context7",
        "remote_tool": "query_docs",
    }


def test_wrapper_maps_is_error_to_failed_tool_result() -> None:
    tool = MCPToolDefinition("danger", "Danger", {"type": "object"})
    runtime = FakeRuntime(MCPToolCallResult((MCPContent("text", "no"),), is_error=True))
    wrapper = MCPToolWrapper(
        server_name="s",
        tool=tool,
        client=FakeClient(),  # type: ignore[arg-type]
        runtime=runtime,  # type: ignore[arg-type]
        request_timeout_seconds=10,
    )

    result = wrapper.execute({})

    assert not result.success
    assert result.metadata["error_code"] == "mcp_tool_error"
