"""Tests for MCPClient request matching and tool methods."""

from __future__ import annotations

import asyncio

import pytest

from llm_cli.mcp.client import MCPClient
from llm_cli.mcp.errors import MCPProtocolError, MCPRemoteError, MCPRequestTimeoutError
from llm_cli.mcp.jsonrpc import (
    JsonRpcErrorObject,
    JsonRpcErrorResponse,
    JsonRpcNotification,
    JsonRpcRequest,
    JsonRpcSuccessResponse,
)
from llm_cli.mcp.models import MCPClientState
from llm_cli.mcp.transport import FakeTransport


async def _wait_sent(transport: FakeTransport, count: int) -> None:
    for _ in range(100):
        if len(transport.sent) >= count:
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"expected {count} sent messages")


async def _ready_client() -> tuple[MCPClient, FakeTransport]:
    transport = FakeTransport()
    client = MCPClient(server_name="fake", transport=transport, request_timeout_seconds=0.2)
    task = asyncio.create_task(client.initialize())
    await _wait_sent(transport, 1)
    init = transport.sent[0]
    assert isinstance(init, JsonRpcRequest)
    transport.incoming.put_nowait(
        JsonRpcSuccessResponse(
            init.id,
            {
                "protocolVersion": "2024-11-05",
                "serverInfo": {"name": "fake", "version": "1"},
                "capabilities": {"tools": {}},
            },
        )
    )
    await task
    assert client.state == MCPClientState.READY
    assert isinstance(transport.sent[1], JsonRpcNotification)
    return client, transport


@pytest.mark.asyncio
async def test_client_initialize_and_list_tools_with_pagination() -> None:
    client, transport = await _ready_client()

    list_task = asyncio.create_task(client.list_tools())
    await _wait_sent(transport, 3)
    first = transport.sent[2]
    assert isinstance(first, JsonRpcRequest)
    transport.incoming.put_nowait(
        JsonRpcSuccessResponse(
            first.id,
            {
                "tools": [
                    {
                        "name": "query_docs",
                        "description": "Query docs",
                        "inputSchema": {"type": "object"},
                    }
                ],
                "nextCursor": "next",
            },
        )
    )
    await _wait_sent(transport, 4)
    second = transport.sent[3]
    assert isinstance(second, JsonRpcRequest)
    transport.incoming.put_nowait(
        JsonRpcSuccessResponse(
            second.id,
            {"tools": [{"name": "resolve", "inputSchema": {"type": "object"}}]},
        )
    )

    tools = await list_task
    assert [tool.name for tool in tools] == ["query_docs", "resolve"]
    await client.close()


@pytest.mark.asyncio
async def test_client_concurrent_out_of_order_responses_and_remote_error() -> None:
    client, transport = await _ready_client()
    first_task = asyncio.create_task(client.call_tool("a", {"x": 1}))
    second_task = asyncio.create_task(client.call_tool("b", {"x": 2}))
    await _wait_sent(transport, 4)
    first = transport.sent[2]
    second = transport.sent[3]
    assert isinstance(first, JsonRpcRequest)
    assert isinstance(second, JsonRpcRequest)

    transport.incoming.put_nowait(
        JsonRpcSuccessResponse(second.id, {"content": [{"type": "text", "text": "two"}]})
    )
    transport.incoming.put_nowait(
        JsonRpcSuccessResponse(first.id, {"content": [{"type": "text", "text": "one"}]})
    )

    assert (await first_task).to_text() == "one"
    assert (await second_task).to_text() == "two"

    error_task = asyncio.create_task(client.call_tool("bad", {}))
    await _wait_sent(transport, 5)
    bad = transport.sent[4]
    assert isinstance(bad, JsonRpcRequest)
    transport.incoming.put_nowait(
        JsonRpcErrorResponse(bad.id, JsonRpcErrorObject(-32000, "remote failed"))
    )
    with pytest.raises(MCPRemoteError):
        await error_task
    await client.close()


@pytest.mark.asyncio
async def test_client_timeout_unknown_id_notification_and_close_pending() -> None:
    client, transport = await _ready_client()
    transport.incoming.put_nowait(JsonRpcNotification("tools/list_changed", {}))
    transport.incoming.put_nowait(JsonRpcSuccessResponse(999, {"ignored": True}))
    await asyncio.sleep(0.05)
    assert client.notifications

    with pytest.raises(MCPRequestTimeoutError):
        await client.call_tool("slow", {}, timeout=0.01)

    pending = asyncio.create_task(client.call_tool("never", {}))
    await _wait_sent(transport, 4)
    await client.close()
    with pytest.raises(MCPProtocolError):
        await pending


@pytest.mark.asyncio
async def test_client_rejects_call_before_initialize() -> None:
    client = MCPClient(server_name="fake", transport=FakeTransport())
    with pytest.raises(MCPProtocolError):
        await client.call_tool("x", {})
