"""Dedicated background asyncio runtime for synchronous tool execution."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Coroutine
from concurrent.futures import TimeoutError as FutureTimeoutError
from typing import Any

from llm_cli.mcp.errors import MCPConnectionError, MCPRequestTimeoutError


class MCPRuntime:
    """Own a single asyncio loop in a background thread."""

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._closed = False

    @property
    def is_running(self) -> bool:
        return self._loop is not None and self._loop.is_running() and not self._closed

    def start(self) -> None:
        if self.is_running:
            return
        if self._closed:
            raise MCPConnectionError("MCP runtime is closed")
        self._thread = threading.Thread(target=self._run_loop, name="llm-cli-mcp", daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout=5):
            raise MCPConnectionError("MCP runtime failed to start")

    def submit(self, coro: Coroutine[Any, Any, Any], *, timeout: float | None = None) -> Any:
        if self._closed:
            coro.close()
            raise MCPConnectionError("MCP runtime is closed")
        self.start()
        if self._loop is None:
            raise MCPConnectionError("MCP runtime is not running")
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        try:
            return future.result(timeout=timeout)
        except FutureTimeoutError as exc:
            future.cancel()
            raise MCPRequestTimeoutError("MCP runtime task timed out") from exc

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._loop is not None and self._loop.is_running():
            self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread is not None:
            self._thread.join(timeout=5)

    def _run_loop(self) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        self._ready.set()
        loop.run_forever()
        pending = asyncio.all_tasks(loop)
        for task in pending:
            task.cancel()
        if pending:
            loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        loop.close()
