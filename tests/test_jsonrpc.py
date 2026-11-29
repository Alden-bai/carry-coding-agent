"""Tests for MCP JSON-RPC 2.0 codec."""

from __future__ import annotations

import pytest

from llm_cli.mcp.errors import JsonRpcProtocolError
from llm_cli.mcp.jsonrpc import (
    JsonRpcErrorObject,
    JsonRpcErrorResponse,
    JsonRpcNotification,
    JsonRpcRequest,
    JsonRpcSuccessResponse,
    decode_json_rpc_message,
    encode_json_rpc_message,
)


@pytest.mark.parametrize(
    "message",
    [
        JsonRpcRequest("tools/list", 1, {}),
        JsonRpcNotification("notifications/initialized", {}),
        JsonRpcSuccessResponse("abc", {"text": "你好"}),
        JsonRpcErrorResponse(2, JsonRpcErrorObject(-32601, "missing", {"x": 1})),
    ],
)
def test_jsonrpc_round_trip_messages(message) -> None:  # noqa: ANN001
    encoded = encode_json_rpc_message(message)
    assert b" " not in encoded
    assert decode_json_rpc_message(encoded) == message


@pytest.mark.parametrize(
    "raw",
    [
        b'{"jsonrpc":"1.0","method":"x","id":1}',
        b'{"jsonrpc":"2.0","id":1}',
        b'{"jsonrpc":"2.0","method":"x","id":true}',
        b'{"jsonrpc":"2.0","id":1,"result":{},"error":{"code":1,"message":"x"}}',
        b'{"jsonrpc":"2.0","id":1,"result":NaN}',
        b"not-json",
    ],
)
def test_jsonrpc_invalid_messages_raise_stable_protocol_error(raw: bytes) -> None:
    with pytest.raises(JsonRpcProtocolError) as exc_info:
        decode_json_rpc_message(raw)
    assert "secret" not in str(exc_info.value).lower()


def test_jsonrpc_rejects_nan_on_encode() -> None:
    with pytest.raises(JsonRpcProtocolError):
        encode_json_rpc_message(JsonRpcSuccessResponse(1, float("nan")))
