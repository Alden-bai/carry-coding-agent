"""Tests for MCP background runtime."""

from __future__ import annotations

import asyncio
import threading
import time

import pytest

from llm_cli.mcp.errors import MCPConnectionError, MCPRequestTimeoutError
from llm_cli.mcp.runtime import MCPRuntime


async def _thread_id_after(delay: float = 0) -> int:
    await asyncio.sleep(delay)
    return threading.get_ident()


def test_runtime_reuses_background_loop_and_propagates_results() -> None:
    runtime = MCPRuntime()
    try:
        first = runtime.submit(_thread_id_after())
        second = runtime.submit(_thread_id_after())
        assert first == second
        assert first != threading.get_ident()
    finally:
        runtime.close()


def test_runtime_timeout_and_close() -> None:
    runtime = MCPRuntime()
    try:
        with pytest.raises(MCPRequestTimeoutError):
            runtime.submit(_thread_id_after(1), timeout=0.01)
    finally:
        runtime.close()
    time.sleep(0.05)
    assert not runtime.is_running
    with pytest.raises(MCPConnectionError):
        runtime.submit(_thread_id_after())
