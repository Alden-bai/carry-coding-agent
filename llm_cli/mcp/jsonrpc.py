"""JSON-RPC 2.0 message models and codec."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, TypeAlias

from llm_cli.mcp.errors import JsonRpcProtocolError

JsonRpcId: TypeAlias = str | int
JsonValue: TypeAlias = Any


@dataclass(frozen=True, slots=True)
class JsonRpcRequest:
    method: str
    id: JsonRpcId
    params: JsonValue | None = None


@dataclass(frozen=True, slots=True)
class JsonRpcNotification:
    method: str
    params: JsonValue | None = None


@dataclass(frozen=True, slots=True)
class JsonRpcSuccessResponse:
    id: JsonRpcId
    result: JsonValue


@dataclass(frozen=True, slots=True)
class JsonRpcErrorObject:
    code: int
    message: str
    data: JsonValue | None = None


@dataclass(frozen=True, slots=True)
class JsonRpcErrorResponse:
    id: JsonRpcId
    error: JsonRpcErrorObject


JsonRpcMessage: TypeAlias = (
    JsonRpcRequest | JsonRpcNotification | JsonRpcSuccessResponse | JsonRpcErrorResponse
)


def encode_json_rpc_message(message: JsonRpcMessage) -> bytes:
    """Encode one message as compact UTF-8 JSON without NaN/Infinity."""
    data = _message_to_dict(message)
    try:
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode(
            "utf-8"
        )
    except (TypeError, ValueError) as exc:
        raise JsonRpcProtocolError(f"Invalid JSON-RPC value: {type(exc).__name__}") from exc


def encode_json_rpc_line(message: JsonRpcMessage) -> bytes:
    return encode_json_rpc_message(message) + b"\n"


def decode_json_rpc_message(raw: str | bytes | bytearray) -> JsonRpcMessage:
    """Decode and strictly validate a JSON-RPC 2.0 message."""
    if isinstance(raw, (bytes, bytearray)):
        try:
            raw = bytes(raw).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise JsonRpcProtocolError("Invalid UTF-8 JSON-RPC message") from exc
    try:
        data = json.loads(raw, parse_constant=_reject_constant)
    except (json.JSONDecodeError, ValueError) as exc:
        raise JsonRpcProtocolError("Invalid JSON-RPC JSON") from exc
    if not isinstance(data, dict):
        raise JsonRpcProtocolError("JSON-RPC message must be an object")
    if data.get("jsonrpc") != "2.0":
        raise JsonRpcProtocolError("JSON-RPC version must be 2.0")

    has_method = "method" in data
    has_id = "id" in data
    if has_method:
        method = data.get("method")
        if not isinstance(method, str) or not method:
            raise JsonRpcProtocolError("JSON-RPC method must be a non-empty string")
        params = data.get("params")
        if has_id:
            return JsonRpcRequest(method=method, id=_validate_id(data["id"]), params=params)
        return JsonRpcNotification(method=method, params=params)

    has_result = "result" in data
    has_error = "error" in data
    if has_result == has_error:
        raise JsonRpcProtocolError("JSON-RPC response must contain exactly one of result or error")
    if not has_id:
        raise JsonRpcProtocolError("JSON-RPC response requires id")
    response_id = _validate_id(data["id"])
    if has_result:
        return JsonRpcSuccessResponse(id=response_id, result=data["result"])
    return JsonRpcErrorResponse(id=response_id, error=_decode_error(data["error"]))


def _message_to_dict(message: JsonRpcMessage) -> dict[str, Any]:
    if isinstance(message, JsonRpcRequest):
        data: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": _validate_id(message.id),
            "method": message.method,
        }
        if message.params is not None:
            data["params"] = message.params
        return data
    if isinstance(message, JsonRpcNotification):
        data = {"jsonrpc": "2.0", "method": message.method}
        if message.params is not None:
            data["params"] = message.params
        return data
    if isinstance(message, JsonRpcSuccessResponse):
        return {"jsonrpc": "2.0", "id": _validate_id(message.id), "result": message.result}
    if isinstance(message, JsonRpcErrorResponse):
        error: dict[str, Any] = {"code": message.error.code, "message": message.error.message}
        if message.error.data is not None:
            error["data"] = message.error.data
        return {"jsonrpc": "2.0", "id": _validate_id(message.id), "error": error}
    raise JsonRpcProtocolError("Unknown JSON-RPC message type")


def _decode_error(value: object) -> JsonRpcErrorObject:
    if not isinstance(value, dict):
        raise JsonRpcProtocolError("JSON-RPC error must be an object")
    code = value.get("code")
    message = value.get("message")
    if isinstance(code, bool) or not isinstance(code, int):
        raise JsonRpcProtocolError("JSON-RPC error code must be an integer")
    if not isinstance(message, str):
        raise JsonRpcProtocolError("JSON-RPC error message must be a string")
    return JsonRpcErrorObject(code=code, message=message, data=value.get("data"))


def _validate_id(value: object) -> JsonRpcId:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise JsonRpcProtocolError("JSON-RPC id must be a string or integer")
    return value


def _reject_constant(value: str) -> None:
    raise ValueError(f"Invalid JSON constant: {value}")
