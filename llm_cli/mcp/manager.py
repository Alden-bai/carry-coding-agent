"""MCP server lifecycle manager and dynamic tool registration."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from llm_cli.mcp.client import MCPClient
from llm_cli.mcp.config import MCPServerConfig
from llm_cli.mcp.errors import MCPConfigError, MCPError
from llm_cli.mcp.http_transport import HTTPMCPTransport
from llm_cli.mcp.models import MCPServerState
from llm_cli.mcp.runtime import MCPRuntime
from llm_cli.mcp.stdio_transport import StdioMCPTransport
from llm_cli.mcp.tool_wrapper import MCPToolWrapper, normalize_mcp_tool_name
from llm_cli.mcp.transport import MCPTransport
from llm_cli.tools.registry import ToolRegistry

TransportFactory = Callable[[MCPServerConfig], MCPTransport]


@dataclass(slots=True)
class MCPServerRuntime:
    config: MCPServerConfig
    client: MCPClient | None = None
    tool_names: list[str] = field(default_factory=list)
    state: MCPServerState = MCPServerState.DISABLED
    error: str | None = None


@dataclass(frozen=True, slots=True)
class MCPManagerSummary:
    connected_servers: int
    registered_tools: int
    warnings: tuple[str, ...] = ()


class MCPManager:
    """Connect configured MCP servers and register wrappers."""

    def __init__(
        self,
        *,
        configs: list[MCPServerConfig],
        registry: ToolRegistry,
        runtime: MCPRuntime | None = None,
        transport_factory: TransportFactory | None = None,
    ) -> None:
        self._configs = configs
        self._registry = registry
        self._runtime = runtime or MCPRuntime()
        self._transport_factory = transport_factory or _default_transport
        self._lock = threading.Lock()
        self._runtimes: dict[str, MCPServerRuntime] = {
            config.name: MCPServerRuntime(config=config) for config in configs
        }

    @property
    def runtimes(self) -> dict[str, MCPServerRuntime]:
        return self._runtimes

    def connect_all(self) -> MCPManagerSummary:
        warnings: list[str] = []
        connected = 0
        registered = 0
        with self._lock:
            for config in self._configs:
                runtime = self._runtimes[config.name]
                if not config.enabled:
                    runtime.state = MCPServerState.DISABLED
                    continue
                if runtime.state == MCPServerState.READY:
                    connected += 1
                    registered += len(runtime.tool_names)
                    continue
                try:
                    count = self._runtime.submit(
                        self._connect_one(runtime),
                        timeout=config.startup_timeout_seconds + config.request_timeout_seconds + 1,
                    )
                except Exception as exc:
                    runtime.state = MCPServerState.FAILED
                    runtime.error = str(exc)
                    if config.required:
                        raise MCPConfigError(
                            f"required MCP server failed to connect: {config.name}: {exc}"
                        ) from exc
                    warnings.append(f"{config.name} failed to connect: {exc}")
                    continue
                connected += 1
                registered += count
        return MCPManagerSummary(
            connected_servers=connected,
            registered_tools=registered,
            warnings=tuple(warnings),
        )

    async def _connect_one(self, runtime: MCPServerRuntime) -> int:
        config = runtime.config
        runtime.state = MCPServerState.CONNECTING
        transport = self._transport_factory(config)
        client = MCPClient(
            server_name=config.name,
            transport=transport,
            request_timeout_seconds=config.request_timeout_seconds,
        )
        await client.initialize()
        tools = await client.list_tools()
        wrappers: list[MCPToolWrapper] = []
        names: set[str] = set()
        for tool in tools:
            wrapper_name = normalize_mcp_tool_name(config.name, tool.name)
            if wrapper_name in names:
                raise MCPConfigError(f"normalized MCP tool name conflict: {wrapper_name}")
            if self._registry.is_registered(wrapper_name):
                raise MCPConfigError(f"MCP tool conflicts with existing tool: {wrapper_name}")
            names.add(wrapper_name)
            wrappers.append(
                MCPToolWrapper(
                    server_name=config.name,
                    tool=tool,
                    client=client,
                    runtime=self._runtime,
                    request_timeout_seconds=config.request_timeout_seconds,
                )
            )
        registered: list[str] = []
        try:
            for wrapper in wrappers:
                self._registry.register(wrapper)
                registered.append(wrapper.name)
        except Exception:
            for name in registered:
                if self._registry.is_registered(name):
                    self._registry.unregister(name)
            await client.close()
            raise
        runtime.client = client
        runtime.tool_names = registered
        runtime.state = MCPServerState.READY
        runtime.error = None
        return len(registered)

    def close_all(self) -> None:
        for runtime in self._runtimes.values():
            for name in list(runtime.tool_names):
                if self._registry.is_registered(name):
                    self._registry.unregister(name)
            runtime.tool_names.clear()
            if runtime.client is not None:
                try:
                    self._runtime.submit(runtime.client.close(), timeout=5)
                except MCPError:
                    pass
                runtime.client = None
            if runtime.state != MCPServerState.DISABLED:
                runtime.state = MCPServerState.CLOSED
        self._runtime.close()

    def format_status(self) -> str:
        if not self._runtimes:
            return "No MCP servers configured."
        lines: list[str] = []
        for runtime in self._runtimes.values():
            error = f" error={runtime.error}" if runtime.error else ""
            lines.append(
                f"{runtime.config.name} ({runtime.config.transport}): "
                f"{runtime.state.value}, tools={len(runtime.tool_names)}{error}"
            )
        return "\n".join(lines)


def _default_transport(config: MCPServerConfig) -> MCPTransport:
    if config.transport == "stdio":
        return StdioMCPTransport(config)
    if config.transport == "streamable_http":
        return HTTPMCPTransport(config)
    raise MCPConfigError(f"unknown MCP transport {config.transport}")
