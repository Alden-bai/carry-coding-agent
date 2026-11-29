"""Streamable HTTP MCP transport."""

from __future__ import annotations

import asyncio
from urllib.parse import urlparse

import httpx

from llm_cli.mcp.config import MCPServerConfig, redact_mapping
from llm_cli.mcp.errors import (
    JsonRpcProtocolError,
    MCPConnectionError,
    MCPHTTPError,
    MCPUnsupportedCapabilityError,
)
from llm_cli.mcp.jsonrpc import JsonRpcMessage, decode_json_rpc_message, encode_json_rpc_message
from llm_cli.mcp.transport import DEFAULT_MAX_RESPONSE_BYTES


class HTTPMCPTransport:
    """POST-per-message Streamable HTTP transport."""

    def __init__(
        self,
        config: MCPServerConfig,
        *,
        client: httpx.AsyncClient | None = None,
        max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
    ) -> None:
        self._config = config
        self._client = client
        self._owns_client = client is None
        self._connected = False
        self._outgoing: asyncio.Queue[JsonRpcMessage] = asyncio.Queue()
        self._session_id: str | None = None
        self._max_response_bytes = max_response_bytes

    @property
    def is_connected(self) -> bool:
        return self._connected

    @property
    def session_id(self) -> str | None:
        return self._session_id

    async def connect(self) -> None:
        if self._client is None:
            timeout = httpx.Timeout(self._config.request_timeout_seconds)
            self._client = httpx.AsyncClient(timeout=timeout, follow_redirects=False)
        self._connected = True

    async def send(self, message: JsonRpcMessage) -> None:
        if not self._connected:
            raise MCPConnectionError(
                "HTTP transport is not connected", server_name=self._config.name
            )
        await self._outgoing.put(message)

    async def receive(self) -> JsonRpcMessage:
        if not self._connected or self._client is None:
            raise MCPConnectionError(
                "HTTP transport is not connected", server_name=self._config.name
            )
        message = await self._outgoing.get()
        headers = dict(self._config.headers)
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        try:
            response = await self._client.post(
                self._config.url or "",
                content=encode_json_rpc_message(message),
                headers={**headers, "content-type": "application/json"},
            )
        except httpx.RequestError as exc:
            raise MCPConnectionError(
                f"HTTP MCP request failed: {exc.__class__.__name__}",
                server_name=self._config.name,
            ) from exc
        self._check_redirect(response)
        if response.status_code >= 400 or response.status_code < 200:
            raise MCPHTTPError(
                f"HTTP MCP endpoint returned {response.status_code}",
                server_name=self._config.name,
            )
        content_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
        if content_type == "text/event-stream":
            raise MCPUnsupportedCapabilityError(
                "streaming SSE MCP responses are unsupported",
                server_name=self._config.name,
            )
        if content_type and content_type != "application/json":
            raise MCPHTTPError(
                f"HTTP MCP endpoint returned unsupported content type {content_type}",
                server_name=self._config.name,
            )
        if len(response.content) > self._max_response_bytes:
            raise MCPHTTPError(
                "HTTP MCP response exceeded maximum size", server_name=self._config.name
            )
        session_id = response.headers.get("Mcp-Session-Id") or response.headers.get(
            "mcp-session-id"
        )
        if session_id:
            self._session_id = session_id
        try:
            return decode_json_rpc_message(response.content)
        except JsonRpcProtocolError:
            raise

    async def close(self) -> None:
        self._connected = False
        if self._owns_client and self._client is not None:
            await self._client.aclose()
        self._client = None

    def _check_redirect(self, response: httpx.Response) -> None:
        if response.status_code not in {301, 302, 303, 307, 308}:
            return
        location = response.headers.get("location", "")
        if not location:
            return
        original = urlparse(self._config.url or "")
        target = urlparse(location)
        if target.netloc and target.netloc != original.netloc:
            _ = redact_mapping(self._config.headers)
            raise MCPHTTPError(
                "HTTP MCP redirect to a different host was refused",
                server_name=self._config.name,
            )
