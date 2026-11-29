"""MCP error hierarchy with safe public messages."""

from __future__ import annotations

from llm_cli.permissions.sensitive_paths import redact_sensitive_string


class MCPError(RuntimeError):
    """Base MCP error that never intentionally exposes secrets."""

    def __init__(self, message: str, *, server_name: str | None = None) -> None:
        self.server_name = server_name
        safe = redact_sensitive_string(message)
        if server_name and server_name not in safe:
            safe = f"{server_name}: {safe}"
        super().__init__(safe)


class MCPConfigError(MCPError):
    """Invalid MCP configuration."""


class MCPTransportError(MCPError):
    """Transport-level failure."""


class MCPConnectionError(MCPTransportError):
    """Transport connection failed or was closed."""


class MCPProcessExitedError(MCPTransportError):
    """stdio MCP process exited unexpectedly."""


class MCPHTTPError(MCPTransportError):
    """HTTP MCP endpoint returned an error."""


class MCPProtocolError(MCPError):
    """MCP protocol failure."""


class JsonRpcProtocolError(MCPProtocolError):
    """Invalid JSON-RPC 2.0 message."""


class MCPInitializeError(MCPProtocolError):
    """MCP initialize handshake failed."""


class MCPRequestTimeoutError(MCPError):
    """MCP request timed out."""


class MCPRemoteError(MCPError):
    """Remote MCP server returned JSON-RPC error."""


class MCPToolError(MCPError):
    """Remote MCP tool failed."""


class MCPUnsupportedCapabilityError(MCPError):
    """Remote MCP capability is not supported by this client."""
