"""stdio MCP transport."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Mapping
from contextlib import suppress

from llm_cli.mcp.config import MCPServerConfig
from llm_cli.mcp.errors import (
    JsonRpcProtocolError,
    MCPConnectionError,
    MCPProcessExitedError,
    MCPTransportError,
)
from llm_cli.mcp.jsonrpc import JsonRpcMessage, decode_json_rpc_message, encode_json_rpc_line
from llm_cli.mcp.transport import DEFAULT_MAX_MESSAGE_BYTES
from llm_cli.permissions.sensitive_paths import redact_sensitive_string

_PLATFORM_ENV_KEYS = ("SystemRoot", "WINDIR", "COMSPEC", "PATHEXT", "TMPDIR", "TEMP", "TMP")


def build_isolated_env(
    configured_env: Mapping[str, str],
    parent_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    parent = os.environ if parent_env is None else parent_env
    env: dict[str, str] = {}
    if "PATH" in parent:
        env["PATH"] = parent["PATH"]
    for key in _PLATFORM_ENV_KEYS:
        if key in parent:
            env[key] = parent[key]
    env.update(configured_env)
    return env


class StdioMCPTransport:
    """Line-delimited JSON-RPC over child process stdin/stdout."""

    def __init__(
        self,
        config: MCPServerConfig,
        *,
        parent_env: Mapping[str, str] | None = None,
        max_message_bytes: int = DEFAULT_MAX_MESSAGE_BYTES,
        stderr_limit_chars: int = 4096,
    ) -> None:
        self._config = config
        self._parent_env = parent_env
        self._max_message_bytes = max_message_bytes
        self._stderr_limit_chars = stderr_limit_chars
        self._process: asyncio.subprocess.Process | None = None
        self._stderr_task: asyncio.Task[None] | None = None
        self._stderr_tail = ""
        self._closing = False

    @property
    def is_connected(self) -> bool:
        return self._process is not None and self._process.returncode is None and not self._closing

    @property
    def stderr_tail(self) -> str:
        return self._stderr_tail

    async def connect(self) -> None:
        if self.is_connected:
            return
        if not self._config.command:
            raise MCPConnectionError("stdio command is missing", server_name=self._config.name)
        try:
            self._process = await asyncio.create_subprocess_exec(
                self._config.command,
                *self._config.args,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=build_isolated_env(self._config.env, self._parent_env),
            )
        except OSError as exc:
            raise MCPConnectionError(
                f"failed to start MCP server process: {exc.__class__.__name__}",
                server_name=self._config.name,
            ) from exc
        self._closing = False
        self._stderr_task = asyncio.create_task(self._read_stderr())

    async def send(self, message: JsonRpcMessage) -> None:
        process = self._process
        if process is None or process.stdin is None or not self.is_connected:
            raise MCPConnectionError("stdio transport is closed", server_name=self._config.name)
        try:
            process.stdin.write(encode_json_rpc_line(message))
            await process.stdin.drain()
        except (BrokenPipeError, ConnectionError) as exc:
            raise MCPTransportError(
                "failed to write to MCP stdio", server_name=self._config.name
            ) from exc

    async def receive(self) -> JsonRpcMessage:
        process = self._process
        if process is None or process.stdout is None:
            raise MCPConnectionError(
                "stdio transport is not connected", server_name=self._config.name
            )
        while True:
            line = await process.stdout.readline()
            if not line:
                if process.returncode is None:
                    raise MCPConnectionError("MCP stdio closed", server_name=self._config.name)
                raise MCPProcessExitedError(
                    f"MCP process exited with code {process.returncode}",
                    server_name=self._config.name,
                )
            if line in {b"\n", b"\r\n"}:
                continue
            if len(line) > self._max_message_bytes:
                raise JsonRpcProtocolError(
                    "MCP stdio message exceeded maximum size", server_name=self._config.name
                )
            return decode_json_rpc_message(line)

    async def close(self) -> None:
        if self._closing:
            return
        self._closing = True
        process = self._process
        if process is None:
            return
        if process.stdin is not None and not process.stdin.is_closing():
            process.stdin.close()
            with suppress(Exception):
                await process.stdin.wait_closed()
        try:
            await asyncio.wait_for(process.wait(), timeout=1.0)
        except TimeoutError:
            process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=1.0)
            except TimeoutError:
                process.kill()
                await process.wait()
        if self._stderr_task is not None:
            self._stderr_task.cancel()
            with suppress(BaseException):
                await self._stderr_task

    async def _read_stderr(self) -> None:
        process = self._process
        if process is None or process.stderr is None:
            return
        while True:
            chunk = await process.stderr.readline()
            if not chunk:
                return
            text = _sanitize_log(chunk.decode("utf-8", errors="replace"))
            self._stderr_tail = (self._stderr_tail + text)[-self._stderr_limit_chars :]


def _sanitize_log(text: str) -> str:
    redacted = redact_sensitive_string(text)
    return "".join(ch if ch in "\n\t" or ord(ch) >= 32 else "?" for ch in redacted)
