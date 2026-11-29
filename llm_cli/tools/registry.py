"""Tool registry and API definition conversion."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from llm_cli.agent_config import AgentMode
from llm_cli.permissions.models import PermissionMode
from llm_cli.permissions.modes import is_tool_exposed_in_mode
from llm_cli.tools.base import BaseTool
from llm_cli.tools.bash import BashTool
from llm_cli.tools.edit_file import EditFileTool
from llm_cli.tools.errors import ToolErrorCode
from llm_cli.tools.glob_tool import GlobTool
from llm_cli.tools.grep import GrepTool
from llm_cli.tools.read_file import ReadFileTool
from llm_cli.tools.result import ToolResult
from llm_cli.tools.validation import error_metadata
from llm_cli.tools.write_file import WriteFileTool


class ToolRegistry:
    """Ordered registry for local tools."""

    def __init__(self) -> None:
        self._tools: OrderedDict[str, BaseTool] = OrderedDict()
        self._disabled: set[str] = set()

    def register(self, tool: BaseTool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Tool already registered: {tool.name}")
        self._tools[tool.name] = tool

    def unregister(self, name: str) -> None:
        if name not in self._tools:
            raise KeyError(f"Tool not registered: {name}")
        del self._tools[name]
        self._disabled.discard(name)

    def unregister_many(self, names: list[str]) -> None:
        for name in names:
            if name in self._tools:
                self.unregister(name)

    def enable(self, name: str) -> None:
        self.get(name)
        self._disabled.discard(name)

    def disable(self, name: str) -> None:
        self.get(name)
        self._disabled.add(name)

    def get(self, name: str) -> BaseTool:
        try:
            return self._tools[name]
        except KeyError as exc:
            raise KeyError(f"Tool not registered: {name}") from exc

    def list_all(self) -> list[BaseTool]:
        return list(self._tools.values())

    def list_enabled(self) -> list[BaseTool]:
        return [tool for name, tool in self._tools.items() if name not in self._disabled]

    def is_registered(self, name: str) -> bool:
        return name in self._tools

    def is_enabled(self, name: str) -> bool:
        return name in self._tools and name not in self._disabled

    def is_allowed_in_mode(self, name: str, mode: AgentMode) -> bool:
        if name not in self._tools:
            return False
        return is_tool_exposed_in_mode(self._tools[name], PermissionMode(mode))

    def list_enabled_for_mode(self, mode: AgentMode) -> list[BaseTool]:
        permission_mode = PermissionMode(mode)
        return [
            tool for tool in self.list_enabled() if is_tool_exposed_in_mode(tool, permission_mode)
        ]

    def to_api_tools(self, *, mode: AgentMode | None = None) -> list[dict[str, Any]]:
        tools = self.list_enabled() if mode is None else self.list_enabled_for_mode(mode)
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "input_schema": dict(tool.input_schema),
            }
            for tool in tools
        ]

    def execute(
        self,
        name: str,
        arguments: Mapping[str, Any],
        *,
        mode: AgentMode = "normal",
    ) -> ToolResult:
        if name not in self._tools:
            return ToolResult.fail(
                name,
                f"Tool not found: {name}",
                metadata=error_metadata(ToolErrorCode.TOOL_NOT_FOUND),
            )
        if name in self._disabled:
            return ToolResult.fail(
                name,
                f"Tool is disabled: {name}",
                metadata=error_metadata(ToolErrorCode.TOOL_DISABLED),
            )
        if not is_tool_exposed_in_mode(self._tools[name], PermissionMode(mode)):
            return ToolResult.fail(
                name,
                f"Tool is not allowed in {mode} mode: {name}",
                metadata=error_metadata(ToolErrorCode.TOOL_NOT_ALLOWED_IN_MODE),
            )
        return self._tools[name].execute(arguments)


def create_default_registry(
    workspace_root: str | Path,
    *,
    max_output_chars: int = 20_000,
    bash_timeout_seconds: float = 30,
    disabled_tools: list[str] | None = None,
) -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(GlobTool(workspace_root))
    registry.register(GrepTool(workspace_root))
    registry.register(ReadFileTool(workspace_root, max_output_chars=max_output_chars))
    registry.register(EditFileTool(workspace_root))
    registry.register(WriteFileTool(workspace_root))
    registry.register(
        BashTool(
            workspace_root,
            default_timeout_seconds=bash_timeout_seconds,
            max_output_chars=max_output_chars,
        )
    )
    for name in disabled_tools or []:
        registry.disable(name)
    return registry
