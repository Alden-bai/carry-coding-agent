"""MCP transport protocol and fake transport for tests."""

from __future__ import annotations

import asyncio
from typing import Protocol

from llm_cli.mcp.errors import MCPConnectionError, MCPTransportError
from llm_cli.mcp.jsonrpc import JsonRpcMessage

DEFAULT_MAX_MESSAGE_BYTES = 1_000_000
DEFAULT_MAX_RESPONSE_BYTES = 2_000_000


class MCPTransport(Protocol):
    async def connect(self) -> None: ...

    async def send(self, message: JsonRpcMessage) -> None: ...

    async def receive(self) -> JsonRpcMessage: ...

    async def close(self) -> None: ...

    @property
    def is_connected(self) -> bool: ...


class FakeTransport:
    """In-memory transport useful for MCPClient unit tests."""

    def __init__(self) -> None:
        self.sent: list[JsonRpcMessage] = []
        self.incoming: asyncio.Queue[JsonRpcMessage | BaseException] = asyncio.Queue()
        self.connected = False

    @property
    def is_connected(self) -> bool:
        return self.connected

    async def connect(self) -> None:
        self.connected = True

    async def send(self, message: JsonRpcMessage) -> None:
        if not self.connected:
            raise MCPConnectionError("Transport is not connected")
        self.sent.append(message)

    async def receive(self) -> JsonRpcMessage:
        if not self.connected:
            raise MCPConnectionError("Transport is not connected")
        item = await self.incoming.get()
        if isinstance(item, BaseException):
            raise item
        return item

    async def close(self) -> None:
        self.connected = False
        self.incoming.put_nowait(MCPTransportError("Transport closed"))
