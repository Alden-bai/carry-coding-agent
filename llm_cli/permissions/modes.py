"""Permission mode default policy."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llm_cli.permissions.models import PermissionDecision, PermissionMode

if TYPE_CHECKING:
    from llm_cli.tools.base import BaseTool

READ_ONLY_TOOL_NAMES = frozenset({"read_file", "glob", "grep"})
WRITE_TOOL_NAMES = frozenset({"write_file", "edit_file"})


def parse_permission_mode(value: str) -> PermissionMode:
    """Parse a permission mode with a clear error for callers to wrap."""
    return PermissionMode(value.strip().lower().replace("-", "_"))


def is_tool_exposed_in_mode(tool: "BaseTool", mode: PermissionMode) -> bool:
    """Return whether the tool should be advertised to the model in this mode."""
    if getattr(tool, "source", "builtin") == "mcp":
        return True
    if mode == PermissionMode.PLAN:
        return tool.name in READ_ONLY_TOOL_NAMES
    return True


def mode_default_decision(tool: "BaseTool", mode: PermissionMode) -> PermissionDecision:
    """Return the default permission decision for a tool after hard checks pass."""
    if getattr(tool, "source", "builtin") == "mcp":
        if mode == PermissionMode.PLAN:
            return PermissionDecision.DENY
        if mode in {PermissionMode.DEFAULT, PermissionMode.ACCEPT_EDITS}:
            return PermissionDecision.ASK
        if mode == PermissionMode.BYPASS_PERMISSIONS:
            return PermissionDecision.ALLOW
    if mode == PermissionMode.PLAN:
        return PermissionDecision.ALLOW if _is_read_only(tool) else PermissionDecision.DENY
    if mode == PermissionMode.DEFAULT:
        return PermissionDecision.ALLOW if _is_read_only(tool) else PermissionDecision.ASK
    if mode == PermissionMode.ACCEPT_EDITS:
        return PermissionDecision.ASK if tool.executes_commands else PermissionDecision.ALLOW
    if mode == PermissionMode.BYPASS_PERMISSIONS:
        return PermissionDecision.ALLOW
    return PermissionDecision.DENY


def mode_reason(tool: "BaseTool", mode: PermissionMode, decision: PermissionDecision) -> str:
    if decision == PermissionDecision.ALLOW:
        return f"{mode.value} mode allows {tool.name} by default."
    if decision == PermissionDecision.ASK:
        return f"{mode.value} mode requires confirmation for {tool.name}."
    return f"{mode.value} mode does not allow {tool.name}."


def _is_read_only(tool: "BaseTool") -> bool:
    return not tool.mutates_filesystem and not tool.executes_commands
