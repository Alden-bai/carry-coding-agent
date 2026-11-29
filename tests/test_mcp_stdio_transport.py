"""Tests for stdio MCP transport with a temporary fake server."""

from __future__ import annotations

import sys
import textwrap
from pathlib import Path

import pytest

from llm_cli.mcp.config import MCPServerConfig
from llm_cli.mcp.errors import JsonRpcProtocolError
from llm_cli.mcp.jsonrpc import JsonRpcRequest, JsonRpcSuccessResponse
from llm_cli.mcp.stdio_transport import StdioMCPTransport, build_isolated_env


def _fake_server(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "fake_mcp_stdio.py"
    path.write_text(textwrap.dedent(body), encoding="utf-8")
    return path


@pytest.mark.asyncio
async def test_stdio_transport_round_trip_stderr_and_env_isolation(tmp_path: Path) -> None:
    script = _fake_server(
        tmp_path,
        """
        import json
        import os
        import sys

        print("server log TOKEN=should-not-leak", file=sys.stderr, flush=True)
        for line in sys.stdin:
            msg = json.loads(line)
            params = msg.get("params") or {}
            result = {
                "has_llm_api_key": "LLM_API_KEY" in os.environ,
                "has_parent_secret": "PARENT_SECRET" in os.environ,
                "visible": os.environ.get("VISIBLE") == "yes",
                "has_path": "PATH" in os.environ,
                "method": msg["method"],
            }
            print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}), flush=True)
        """,
    )
    config = MCPServerConfig(
        name="stdio",
        transport="stdio",
        command=sys.executable,
        args=(str(script),),
        env={"VISIBLE": "yes"},
    )
    transport = StdioMCPTransport(
        config,
        parent_env={
            "PATH": "/bin",
            "LLM_API_KEY": "real-parent-secret",
            "PARENT_SECRET": "hidden",
        },
    )

    await transport.connect()
    await transport.send(JsonRpcRequest("env/check", 1, {}))
    message = await transport.receive()
    await transport.close()

    assert isinstance(message, JsonRpcSuccessResponse)
    assert message.result["has_llm_api_key"] is False
    assert message.result["has_parent_secret"] is False
    assert message.result["visible"] is True
    assert message.result["has_path"] is True
    assert "should-not-leak" not in transport.stderr_tail


@pytest.mark.asyncio
async def test_stdio_transport_invalid_json_and_oversized(tmp_path: Path) -> None:
    invalid_script = _fake_server(
        tmp_path,
        """
        import sys
        sys.stdin.readline()
        print("not-json", flush=True)
        """,
    )
    config = MCPServerConfig(
        name="bad",
        transport="stdio",
        command=sys.executable,
        args=(str(invalid_script),),
    )
    transport = StdioMCPTransport(config)
    await transport.connect()
    await transport.send(JsonRpcRequest("x", 1))
    with pytest.raises(JsonRpcProtocolError):
        await transport.receive()
    await transport.close()

    long_script = _fake_server(
        tmp_path,
        """
        import sys
        sys.stdin.readline()
        print("x" * 100, flush=True)
        """,
    )
    long_transport = StdioMCPTransport(
        MCPServerConfig(
            name="long",
            transport="stdio",
            command=sys.executable,
            args=(str(long_script),),
        ),
        max_message_bytes=10,
    )
    await long_transport.connect()
    await long_transport.send(JsonRpcRequest("x", 1))
    with pytest.raises(JsonRpcProtocolError):
        await long_transport.receive()
    await long_transport.close()


def test_build_isolated_env_does_not_copy_parent() -> None:
    env = build_isolated_env(
        {"VISIBLE": "yes"},
        {"PATH": "/bin", "LLM_API_KEY": "secret", "OTHER": "hidden"},
    )
    assert env == {"PATH": "/bin", "VISIBLE": "yes"}
