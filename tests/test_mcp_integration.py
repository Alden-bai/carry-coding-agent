"""Integration tests for MCP App lifecycle and slash command routing."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import llm_cli.app as app_module
from llm_cli.agent_config import AgentConfig
from llm_cli.app import App
from llm_cli.commands import ActionKind, parse_input
from llm_cli.config import Settings
from llm_cli.mcp.manager import MCPManagerSummary
from llm_cli.permissions.rules import PermissionRuleEngine
from llm_cli.tools.base import BaseTool
from llm_cli.tools.registry import ToolRegistry
from llm_cli.tools.result import ToolResult
from tests.test_app import _patch_ui


class DummyMCPTool(BaseTool):
    name = "mcp__fake__query"
    description = "Fake MCP query"
    input_schema = {"type": "object", "properties": {}}
    source = "mcp"
    source_name = "fake"
    remote_tool_name = "query"

    def _execute(self, arguments: Mapping[str, Any]) -> ToolResult:
        return ToolResult.ok(self.name, "ok")


class FakeManager:
    instances: list["FakeManager"] = []

    def __init__(self, *, configs, registry: ToolRegistry):  # noqa: ANN001
        self.configs = configs
        self.registry = registry
        self.closed = False
        FakeManager.instances.append(self)

    def connect_all(self) -> MCPManagerSummary:
        self.registry.register(DummyMCPTool())
        return MCPManagerSummary(connected_servers=1, registered_tools=1)

    def close_all(self) -> None:
        self.closed = True
        if self.registry.is_registered("mcp__fake__query"):
            self.registry.unregister("mcp__fake__query")

    def format_status(self) -> str:
        return "fake (stdio): ready, tools=1"


class FakeClient:
    def __init__(self, _settings: Settings) -> None:
        pass


def test_parse_mcp_command() -> None:
    assert parse_input("/mcp").kind == ActionKind.MCP
    assert parse_input("/mcp tools").text == "tools"


def test_app_dispatch_mcp_status(monkeypatch) -> None:
    captured: list[str] = []
    monkeypatch.setattr(app_module, "display_mcp_status", captured.append)
    app = App()

    app._dispatch(parse_input("/mcp"))
    assert captured[-1] == "No MCP servers configured."

    app.mcp_manager = FakeManager(configs=[], registry=ToolRegistry())  # type: ignore[assignment]
    app._dispatch(parse_input("/mcp"))
    assert "fake" in captured[-1]


def test_app_run_registers_mcp_before_rules_and_closes(monkeypatch, tmp_path) -> None:
    _patch_ui(monkeypatch)
    FakeManager.instances.clear()
    welcome: list[str | None] = []

    def fake_load_rules(paths, *, known_tools):  # noqa: ANN001
        assert "mcp__fake__query" in known_tools
        return PermissionRuleEngine.empty()

    monkeypatch.setattr(
        app_module,
        "load_settings",
        lambda: Settings(
            api_key="sk-test",
            model="test-model",
            workspace_root=str(tmp_path),
            agent=AgentConfig(enabled=True),
        ),
    )
    monkeypatch.setattr(app_module, "LLMClient", FakeClient)
    monkeypatch.setattr(app_module, "load_mcp_server_configs", lambda _root: [object()])
    monkeypatch.setattr(app_module, "MCPManager", FakeManager)
    monkeypatch.setattr(app_module, "load_permission_rules", fake_load_rules)
    monkeypatch.setattr(
        app_module,
        "show_welcome",
        lambda _settings, *, mcp_summary=None: welcome.append(mcp_summary),
    )
    monkeypatch.setattr(App, "_repl", lambda self: None)

    app = App()
    exit_code = app.run()

    assert exit_code == 0
    assert welcome == ["Connected to 1 MCP server(s), 1 tools registered."]
    assert FakeManager.instances[0].closed is True
