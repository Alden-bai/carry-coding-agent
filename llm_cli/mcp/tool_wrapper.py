"""Adapt remote MCP tools to the local BaseTool interface."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from llm_cli.agent_config import ToolConcurrency
from llm_cli.mcp.client import MCPClient
from llm_cli.mcp.errors import (
    MCPConnectionError,
    MCPError,
    MCPProtocolError,
    MCPRemoteError,
    MCPRequestTimeoutError,
    MCPToolError,
)
from llm_cli.mcp.models import MCPToolDefinition
from llm_cli.mcp.runtime import MCPRuntime
from llm_cli.tools.base import BaseTool
from llm_cli.tools.result import ToolResult

_NORMALIZE_RE = re.compile(r"[^a-z0-9_]+")


def normalize_mcp_tool_name(server_name: str, tool_name: str) -> str:
    server = _normalize_part(server_name)
    tool = _normalize_part(tool_name)
    return f"mcp__{server}__{tool}"


class MCPToolWrapper(BaseTool):
    """Synchronous BaseTool wrapper for one remote MCP tool."""

    concurrency: ToolConcurrency = "safe"
    source = "mcp"
    external_side_effects = True
    default_risk = "medium"

    def __init__(
        self,
        *,
        server_name: str,
        tool: MCPToolDefinition,
        client: MCPClient,
        runtime: MCPRuntime,
        request_timeout_seconds: float,
    ) -> None:
        self.name = normalize_mcp_tool_name(server_name, tool.name)
        self.description = f"{tool.description}\nSource: MCP server {server_name}"
        self.input_schema = tool.input_schema
        self.source_name = server_name
        self.remote_tool_name = tool.name
        self._client = client
        self._runtime = runtime
        self._request_timeout_seconds = request_timeout_seconds

    def _execute(self, arguments: Mapping[str, Any]) -> ToolResult:
        metadata = {
            "source": "mcp",
            "server": self.source_name,
            "remote_tool": self.remote_tool_name,
        }
        try:
            result = self._runtime.submit(
                self._client.call_tool(
                    self.remote_tool_name,
                    dict(arguments),
                    timeout=self._request_timeout_seconds,
                ),
                timeout=self._request_timeout_seconds + 1,
            )
        except MCPRequestTimeoutError as exc:
            return ToolResult.fail(
                self.name,
                str(exc),
                metadata={**metadata, "error_code": "mcp_request_timeout"},
            )
        except MCPRemoteError as exc:
            return ToolResult.fail(
                self.name,
                str(exc),
                metadata={**metadata, "error_code": "mcp_remote_error"},
            )
        except MCPProtocolError as exc:
            return ToolResult.fail(
                self.name,
                str(exc),
                metadata={**metadata, "error_code": "mcp_protocol_error"},
            )
        except MCPConnectionError as exc:
            return ToolResult.fail(
                self.name,
                str(exc),
                metadata={**metadata, "error_code": "mcp_connection_error"},
            )
        except (MCPToolError, MCPError) as exc:
            return ToolResult.fail(
                self.name,
                str(exc),
                metadata={**metadata, "error_code": "mcp_tool_error"},
            )
        output = result.to_text()
        if result.is_error:
            return ToolResult.fail(
                self.name,
                output or "MCP tool returned an error.",
                output=output,
                truncated=result.truncated,
                metadata={**metadata, "error_code": "mcp_tool_error"},
            )
        return ToolResult.ok(self.name, output, truncated=result.truncated, metadata=metadata)


def _normalize_part(value: str) -> str:
    lowered = value.strip().lower()
    normalized = _NORMALIZE_RE.sub("_", lowered)
    normalized = re.sub(r"_+", "_", normalized).strip("_")
    if not normalized:
        raise ValueError("MCP server and tool names must contain a letter or digit")
    return normalized
