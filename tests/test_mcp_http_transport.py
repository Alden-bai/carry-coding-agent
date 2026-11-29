"""Tests for Streamable HTTP MCP transport using httpx.MockTransport."""

from __future__ import annotations

import httpx
import pytest

from llm_cli.mcp.config import MCPServerConfig
from llm_cli.mcp.errors import MCPConnectionError, MCPHTTPError, MCPUnsupportedCapabilityError
from llm_cli.mcp.http_transport import HTTPMCPTransport
from llm_cli.mcp.jsonrpc import JsonRpcRequest, JsonRpcSuccessResponse


@pytest.mark.asyncio
async def test_http_transport_posts_jsonrpc_and_reuses_session_id() -> None:
    seen_headers: list[httpx.Headers] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.append(request.headers)
        assert request.content == b'{"jsonrpc":"2.0","id":1,"method":"ping"}'
        return httpx.Response(
            200,
            headers={"content-type": "application/json", "Mcp-Session-Id": "session-1"},
            json={"jsonrpc": "2.0", "id": 1, "result": {"ok": True}},
        )

    config = MCPServerConfig(
        name="remote",
        transport="streamable_http",
        url="https://example.test/mcp",
        headers={"Authorization": "Bearer fake"},
    )
    transport = HTTPMCPTransport(
        config, client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )

    await transport.connect()
    await transport.send(JsonRpcRequest("ping", 1))
    message = await transport.receive()

    assert message == JsonRpcSuccessResponse(1, {"ok": True})
    assert transport.session_id == "session-1"
    assert seen_headers[0]["Authorization"] == "Bearer fake"
    await transport.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403, 404, 429, 500])
async def test_http_transport_maps_error_status_without_secret(status: int) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, text="Authorization: Bearer fake")

    config = MCPServerConfig(
        name="remote",
        transport="streamable_http",
        url="https://example.test/mcp",
        headers={"Authorization": "Bearer fake"},
    )
    transport = HTTPMCPTransport(
        config, client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )

    await transport.connect()
    await transport.send(JsonRpcRequest("ping", 1))
    with pytest.raises(MCPHTTPError) as exc_info:
        await transport.receive()
    assert "Bearer fake" not in str(exc_info.value)
    await transport.close()


@pytest.mark.asyncio
async def test_http_transport_invalid_json_connection_error_oversized_and_sse() -> None:
    config = MCPServerConfig(
        name="remote",
        transport="streamable_http",
        url="https://example.test/mcp",
    )

    invalid = HTTPMCPTransport(
        config,
        client=httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda _request: httpx.Response(
                    200, headers={"content-type": "application/json"}, text="{"
                )
            )
        ),
    )
    await invalid.connect()
    await invalid.send(JsonRpcRequest("ping", 1))
    with pytest.raises(Exception):
        await invalid.receive()
    await invalid.close()

    sse = HTTPMCPTransport(
        config,
        client=httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda _request: httpx.Response(200, headers={"content-type": "text/event-stream"})
            )
        ),
    )
    await sse.connect()
    await sse.send(JsonRpcRequest("ping", 1))
    with pytest.raises(MCPUnsupportedCapabilityError):
        await sse.receive()
    await sse.close()

    oversized = HTTPMCPTransport(
        config,
        client=httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda _request: httpx.Response(
                    200,
                    headers={"content-type": "application/json"},
                    content=b"x" * 20,
                )
            )
        ),
        max_response_bytes=10,
    )
    await oversized.connect()
    await oversized.send(JsonRpcRequest("ping", 1))
    with pytest.raises(MCPHTTPError):
        await oversized.receive()
    await oversized.close()

    failing = HTTPMCPTransport(
        config,
        client=httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda _request: (_ for _ in ()).throw(httpx.ConnectError("boom"))
            )
        ),
    )
    await failing.connect()
    await failing.send(JsonRpcRequest("ping", 1))
    with pytest.raises(MCPConnectionError):
        await failing.receive()
    await failing.close()
