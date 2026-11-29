"""MCP client lifecycle and request matching."""

from __future__ import annotations

import asyncio
import json
from contextlib import suppress
from typing import Any

from llm_cli.mcp.errors import (
    MCPInitializeError,
    MCPProtocolError,
    MCPRemoteError,
    MCPRequestTimeoutError,
    MCPToolError,
)
from llm_cli.mcp.jsonrpc import (
    JsonRpcErrorResponse,
    JsonRpcId,
    JsonRpcNotification,
    JsonRpcRequest,
    JsonRpcSuccessResponse,
)
from llm_cli.mcp.models import (
    MCPCapabilities,
    MCPClientState,
    MCPContent,
    MCPImplementationInfo,
    MCPToolCallResult,
    MCPToolDefinition,
)
from llm_cli.mcp.transport import MCPTransport

MAX_TOOL_RESULT_CHARS = 200_000


class MCPClient:
    """Async MCP client that owns initialize, requests and tool calls."""

    def __init__(
        self,
        *,
        server_name: str,
        transport: MCPTransport,
        request_timeout_seconds: float = 60.0,
        client_info: MCPImplementationInfo | None = None,
    ) -> None:
        self.server_name = server_name
        self._transport = transport
        self._request_timeout_seconds = request_timeout_seconds
        self._client_info = client_info or MCPImplementationInfo(name="llm-cli", version="0.5.0")
        self._state = MCPClientState.CREATED
        self._next_request_id = 1
        self._pending: dict[JsonRpcId, asyncio.Future[Any]] = {}
        self._reader_task: asyncio.Task[None] | None = None
        self.protocol_version = ""
        self.server_info: MCPImplementationInfo | None = None
        self.capabilities = MCPCapabilities()
        self.notifications: list[JsonRpcNotification] = []

    @property
    def state(self) -> MCPClientState:
        return self._state

    async def initialize(self) -> None:
        if self._state not in {MCPClientState.CREATED, MCPClientState.CLOSED}:
            raise MCPInitializeError(
                "MCP client is already initialized", server_name=self.server_name
            )
        self._state = MCPClientState.CONNECTING
        try:
            await self._transport.connect()
            self._reader_task = asyncio.create_task(self._reader_loop())
            self._state = MCPClientState.INITIALIZING
            result = await self._request(
                "initialize",
                {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {
                        "name": self._client_info.name,
                        "version": self._client_info.version,
                    },
                },
                timeout=self._request_timeout_seconds,
            )
            self._accept_initialize(result)
            await self._send_notification("notifications/initialized", {})
            self._state = MCPClientState.READY
        except Exception:
            self._state = MCPClientState.FAILED
            self._fail_pending(
                MCPInitializeError("MCP initialize failed", server_name=self.server_name)
            )
            if self._reader_task is not None:
                self._reader_task.cancel()
                with suppress(BaseException):
                    await self._reader_task
            await self._transport.close()
            raise

    async def list_tools(self) -> list[MCPToolDefinition]:
        self._require_ready()
        tools: list[MCPToolDefinition] = []
        seen: set[str] = set()
        cursor: str | None = None
        while True:
            params = {"cursor": cursor} if cursor else {}
            result = await self._request(
                "tools/list", params, timeout=self._request_timeout_seconds
            )
            if not isinstance(result, dict):
                raise MCPProtocolError(
                    "tools/list result must be an object", server_name=self.server_name
                )
            raw_tools = result.get("tools", [])
            if not isinstance(raw_tools, list):
                raise MCPProtocolError(
                    "tools/list tools must be a list", server_name=self.server_name
                )
            for raw in raw_tools:
                tool = self._parse_tool(raw)
                if tool.name in seen:
                    raise MCPProtocolError(
                        f"duplicate MCP tool name {tool.name}",
                        server_name=self.server_name,
                    )
                seen.add(tool.name)
                tools.append(tool)
            next_cursor = result.get("nextCursor")
            if next_cursor is None:
                break
            if not isinstance(next_cursor, str):
                raise MCPProtocolError(
                    "tools/list nextCursor must be a string", server_name=self.server_name
                )
            cursor = next_cursor
        return tools

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> MCPToolCallResult:
        self._require_ready()
        result = await self._request(
            "tools/call",
            {"name": name, "arguments": arguments or {}},
            timeout=timeout or self._request_timeout_seconds,
        )
        if not isinstance(result, dict):
            raise MCPToolError("tools/call result must be an object", server_name=self.server_name)
        return _parse_tool_result(result)

    async def close(self) -> None:
        if self._state in {MCPClientState.CLOSED, MCPClientState.CLOSING}:
            return
        self._state = MCPClientState.CLOSING
        self._fail_pending(MCPProtocolError("MCP client closed", server_name=self.server_name))
        if self._reader_task is not None:
            self._reader_task.cancel()
            with suppress(BaseException):
                await self._reader_task
        await self._transport.close()
        self._state = MCPClientState.CLOSED

    async def _request(self, method: str, params: Any, *, timeout: float) -> Any:
        request_id = self._next_request_id
        self._next_request_id += 1
        loop = asyncio.get_running_loop()
        future: asyncio.Future[Any] = loop.create_future()
        self._pending[request_id] = future
        try:
            await self._transport.send(JsonRpcRequest(method=method, id=request_id, params=params))
            return await asyncio.wait_for(future, timeout=timeout)
        except TimeoutError as exc:
            self._pending.pop(request_id, None)
            raise MCPRequestTimeoutError(
                f"MCP request timed out: {method}",
                server_name=self.server_name,
            ) from exc
        except Exception:
            self._pending.pop(request_id, None)
            raise

    async def _send_notification(self, method: str, params: Any) -> None:
        await self._transport.send(JsonRpcNotification(method=method, params=params))

    async def _reader_loop(self) -> None:
        try:
            while True:
                message = await self._transport.receive()
                if isinstance(message, JsonRpcSuccessResponse):
                    future = self._pending.pop(message.id, None)
                    if future is not None and not future.done():
                        future.set_result(message.result)
                    continue
                if isinstance(message, JsonRpcErrorResponse):
                    future = self._pending.pop(message.id, None)
                    if future is not None and not future.done():
                        future.set_exception(
                            MCPRemoteError(
                                f"remote error {message.error.code}: {message.error.message}",
                                server_name=self.server_name,
                            )
                        )
                    continue
                if isinstance(message, JsonRpcNotification):
                    self.notifications.append(message)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if self._state not in {MCPClientState.CLOSING, MCPClientState.CLOSED}:
                self._state = MCPClientState.FAILED
                self._fail_pending(exc)

    def _accept_initialize(self, result: Any) -> None:
        if not isinstance(result, dict):
            raise MCPInitializeError(
                "initialize result must be an object", server_name=self.server_name
            )
        protocol = result.get("protocolVersion")
        server_info = result.get("serverInfo", {})
        capabilities = result.get("capabilities", {})
        if not isinstance(protocol, str):
            raise MCPInitializeError(
                "initialize result missing protocolVersion", server_name=self.server_name
            )
        if not isinstance(server_info, dict) or not isinstance(capabilities, dict):
            raise MCPInitializeError(
                "initialize result has invalid server metadata", server_name=self.server_name
            )
        self.protocol_version = protocol
        self.server_info = MCPImplementationInfo(
            name=str(server_info.get("name", self.server_name)),
            version=str(server_info.get("version", "")),
        )
        self.capabilities = MCPCapabilities(raw=dict(capabilities))

    def _parse_tool(self, raw: Any) -> MCPToolDefinition:
        if not isinstance(raw, dict):
            raise MCPProtocolError(
                "tool definition must be an object", server_name=self.server_name
            )
        name = raw.get("name")
        if not isinstance(name, str) or not name:
            raise MCPProtocolError("tool definition missing name", server_name=self.server_name)
        description = raw.get("description", "")
        if description is None:
            description = ""
        if not isinstance(description, str):
            raise MCPProtocolError(
                "tool description must be a string", server_name=self.server_name
            )
        input_schema = raw.get("inputSchema", {"type": "object", "properties": {}})
        if not isinstance(input_schema, dict):
            raise MCPProtocolError(
                "tool inputSchema must be an object", server_name=self.server_name
            )
        annotations = raw.get("annotations", {})
        return MCPToolDefinition(
            name=name,
            description=description or f"MCP tool {name}",
            input_schema=dict(input_schema),
            annotations=dict(annotations) if isinstance(annotations, dict) else {},
        )

    def _require_ready(self) -> None:
        if self._state != MCPClientState.READY:
            raise MCPProtocolError(
                f"MCP client is not ready: {self._state.value}",
                server_name=self.server_name,
            )

    def _fail_pending(self, exc: BaseException) -> None:
        for future in self._pending.values():
            if not future.done():
                future.set_exception(exc)
        self._pending.clear()


def _parse_tool_result(result: dict[str, Any]) -> MCPToolCallResult:
    content_items = result.get("content", [])
    if not isinstance(content_items, list):
        raise MCPToolError("tools/call content must be a list")
    content: list[MCPContent] = []
    for item in content_items:
        if not isinstance(item, dict):
            content.append(MCPContent(type="unsupported", text="[unsupported MCP content]"))
            continue
        content_type = str(item.get("type", "unknown"))
        if content_type == "text":
            text = str(item.get("text", ""))
        else:
            text = f"[unsupported MCP content type: {content_type}]"
        content.append(MCPContent(type=content_type, text=_sanitize_text(text), data=item))
    structured = result.get("structuredContent")
    parsed = MCPToolCallResult(
        content=tuple(content),
        is_error=bool(result.get("isError", False)),
        structured_content=structured,
    )
    text = parsed.to_text()
    if len(text) <= MAX_TOOL_RESULT_CHARS:
        return parsed
    truncated_text = text[: MAX_TOOL_RESULT_CHARS - 40] + "\n[truncated MCP tool result]"
    return MCPToolCallResult(
        content=(MCPContent(type="text", text=truncated_text),),
        is_error=parsed.is_error,
        truncated=True,
    )


def _sanitize_text(text: str) -> str:
    text = json.dumps(text, ensure_ascii=False)[1:-1]
    return "".join(ch if ch in "\n\t" or ord(ch) >= 32 else "?" for ch in text)
