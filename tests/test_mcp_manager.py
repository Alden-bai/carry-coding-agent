"""Tests for MCPManager registration lifecycle."""

from __future__ import annotations

import asyncio

import pytest

from llm_cli.mcp.config import MCPServerConfig
from llm_cli.mcp.errors import MCPConfigError, MCPConnectionError
from llm_cli.mcp.jsonrpc import (
    JsonRpcErrorObject,
    JsonRpcErrorResponse,
    JsonRpcMessage,
    JsonRpcNotification,
    JsonRpcRequest,
    JsonRpcSuccessResponse,
)
from llm_cli.mcp.manager import MCPManager
from llm_cli.tools.registry import ToolRegistry


class AutoTransport:
    def __init__(self, server_name: str, *, fail: bool = False, tool_name: str = "query") -> None:
        self.server_name = server_name
        self.fail = fail
        self.tool_name = tool_name
        self.queue: asyncio.Queue[JsonRpcMessage] = asyncio.Queue()
        self.connected = False
        self.calls: list[str] = []

    @property
    def is_connected(self) -> bool:
        return self.connected

    async def connect(self) -> None:
        if self.fail:
            raise MCPConnectionError("failed")
        self.connected = True

    async def send(self, message: JsonRpcMessage) -> None:
        if isinstance(message, JsonRpcNotification):
            return
        assert isinstance(message, JsonRpcRequest)
        if message.method == "initialize":
            await self.queue.put(
                JsonRpcSuccessResponse(
                    message.id,
                    {
                        "protocolVersion": "2024-11-05",
                        "serverInfo": {"name": self.server_name},
                        "capabilities": {"tools": {}},
                    },
                )
            )
        elif message.method == "tools/list":
            await self.queue.put(
                JsonRpcSuccessResponse(
                    message.id,
                    {
                        "tools": [
                            {
                                "name": self.tool_name,
                                "description": "Query",
                                "inputSchema": {"type": "object", "properties": {}},
                            }
                        ]
                    },
                )
            )
        elif message.method == "tools/call":
            self.calls.append(message.params["name"])
            await self.queue.put(
                JsonRpcSuccessResponse(
                    message.id,
                    {"content": [{"type": "text", "text": f"{self.server_name} ok"}]},
                )
            )
        else:
            await self.queue.put(
                JsonRpcErrorResponse(message.id, JsonRpcErrorObject(-32601, "unknown"))
            )

    async def receive(self) -> JsonRpcMessage:
        return await self.queue.get()

    async def close(self) -> None:
        self.connected = False


def test_manager_connects_registers_executes_and_closes() -> None:
    registry = ToolRegistry()
    transports: dict[str, AutoTransport] = {}

    def factory(config: MCPServerConfig) -> AutoTransport:
        transport = AutoTransport(config.name)
        transports[config.name] = transport
        return transport

    manager = MCPManager(
        configs=[
            MCPServerConfig(name="context7", transport="stdio", command="fake"),
            MCPServerConfig(
                name="remote",
                transport="streamable_http",
                url="https://example.test/mcp",
                enabled=False,
            ),
        ],
        registry=registry,
        transport_factory=factory,
    )

    summary = manager.connect_all()

    assert summary.connected_servers == 1
    assert summary.registered_tools == 1
    assert registry.is_registered("mcp__context7__query")
    result = registry.execute("mcp__context7__query", {})
    assert result.success
    assert result.output == "context7 ok"
    assert transports["context7"].calls == ["query"]
    manager.close_all()
    assert not registry.is_registered("mcp__context7__query")
    manager.close_all()


def test_manager_optional_failure_warns_required_failure_raises() -> None:
    registry = ToolRegistry()

    optional = MCPManager(
        configs=[MCPServerConfig(name="bad", transport="stdio", command="fake")],
        registry=registry,
        transport_factory=lambda config: AutoTransport(config.name, fail=True),
    )
    summary = optional.connect_all()
    assert summary.connected_servers == 0
    assert "bad failed" in summary.warnings[0]
    optional.close_all()

    required = MCPManager(
        configs=[MCPServerConfig(name="bad", transport="stdio", command="fake", required=True)],
        registry=ToolRegistry(),
        transport_factory=lambda config: AutoTransport(config.name, fail=True),
    )
    with pytest.raises(MCPConfigError):
        required.connect_all()
    required.close_all()


def test_manager_rejects_tool_conflict_and_rolls_back() -> None:
    registry = ToolRegistry()
    first = MCPManager(
        configs=[
            MCPServerConfig(name="a", transport="stdio", command="fake"),
            MCPServerConfig(name="a!", transport="stdio", command="fake"),
        ],
        registry=registry,
        transport_factory=lambda config: AutoTransport(config.name),
    )

    summary = first.connect_all()

    assert summary.connected_servers == 1
    assert summary.warnings
    assert registry.is_registered("mcp__a__query")
    first.close_all()
