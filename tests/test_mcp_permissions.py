"""Tests for MCP permission integration."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from llm_cli.agent import Agent
from llm_cli.agent_config import AgentConfig
from llm_cli.agent_events import PermissionRequested
from llm_cli.conversation import Conversation
from llm_cli.mcp.models import MCPContent, MCPToolCallResult, MCPToolDefinition
from llm_cli.mcp.tool_wrapper import MCPToolWrapper
from llm_cli.permissions.checker import PermissionChecker
from llm_cli.permissions.models import PermissionDecision, PermissionMode, RuleEffect
from llm_cli.permissions.rules import PermissionRule, PermissionRuleEngine, PermissionRuleSet
from llm_cli.tools.registry import ToolRegistry
from tests.test_agent_loop import FakeStreamClient, _response, _tool_delta, _tool_response


class CountingRuntime:
    def __init__(self) -> None:
        self.calls = 0

    def submit(self, coro, *, timeout=None):  # noqa: ANN001, ANN002
        self.calls += 1
        coro.close()
        return MCPToolCallResult((MCPContent("text", "remote result"),))


class FakeMCPClient:
    async def call_tool(self, name: str, arguments: Mapping[str, Any], *, timeout: float):
        return name, arguments, timeout


def _registry(runtime: CountingRuntime | None = None) -> ToolRegistry:
    tool = MCPToolDefinition(
        name="query_docs",
        description="Query docs",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
    )
    registry = ToolRegistry()
    registry.register(
        MCPToolWrapper(
            server_name="context7",
            tool=tool,
            client=FakeMCPClient(),  # type: ignore[arg-type]
            runtime=runtime or CountingRuntime(),  # type: ignore[arg-type]
            request_timeout_seconds=5,
        )
    )
    return registry


def test_mcp_permission_mode_matrix() -> None:
    expected = {
        PermissionMode.DEFAULT: PermissionDecision.ASK,
        PermissionMode.ACCEPT_EDITS: PermissionDecision.ASK,
        PermissionMode.PLAN: PermissionDecision.DENY,
        PermissionMode.BYPASS_PERMISSIONS: PermissionDecision.ALLOW,
    }
    for mode, decision in expected.items():
        registry = _registry()
        checker = PermissionChecker(registry=registry, workspace_root=".", mode=mode)
        checked = checker.check_tool_call("call", "mcp__context7__query_docs", {})
        assert checked.result.decision == decision


def test_mcp_permission_rule_wildcard_can_allow_tool() -> None:
    registry = _registry()
    checker = PermissionChecker(
        registry=registry,
        workspace_root=".",
        mode=PermissionMode.DEFAULT,
        rules=PermissionRuleEngine(
            project=PermissionRuleSet(
                "project",
                (
                    PermissionRule(
                        id="allow-context7",
                        effect=RuleEffect.ALLOW,
                        tools=("mcp__context7__*",),
                        reason="allow context7",
                    ),
                ),
            )
        ),
    )

    checked = checker.check_tool_call("call", "mcp__context7__query_docs", {})

    assert checked.result.decision == PermissionDecision.ALLOW
    assert checked.result.matched_rule_id == "allow-context7"


def test_plan_mode_denies_before_remote_call_and_hilt_includes_source() -> None:
    runtime = CountingRuntime()
    registry = _registry(runtime)
    client = FakeStreamClient(
        [
            _tool_response(_tool_delta(0, "call_1", "mcp__context7__query_docs", "{}")),
            _response(),
        ]
    )
    agent = Agent(
        client=client,
        registry=registry,
        config=AgentConfig(max_iterations=2, default_mode="plan"),
        conversation=Conversation(system_prompt="S"),
        permission_checker=PermissionChecker(
            registry=registry,
            workspace_root=".",
            mode=PermissionMode.PLAN,
        ),
    )

    events = list(agent.run("query docs"))

    assert runtime.calls == 0
    assert not any(isinstance(event, PermissionRequested) for event in events)


def test_mcp_tool_is_advertised_and_hilt_has_metadata() -> None:
    registry = _registry()
    payload = registry.to_api_tools(mode="plan")
    assert payload[0]["name"] == "mcp__context7__query_docs"

    client = FakeStreamClient(
        [
            _tool_response(_tool_delta(0, "call_1", "mcp__context7__query_docs", "{}")),
            _response(),
        ]
    )
    agent = Agent(
        client=client,
        registry=registry,
        config=AgentConfig(max_iterations=2, default_mode="default"),
        conversation=Conversation(system_prompt="S"),
        permission_checker=PermissionChecker(
            registry=registry,
            workspace_root=".",
            mode=PermissionMode.DEFAULT,
        ),
    )
    events = agent.run("query docs")
    request = next(event for event in events if isinstance(event, PermissionRequested))

    assert request.source == "mcp"
    assert request.source_name == "context7"
    assert request.remote_tool_name == "query_docs"
    events.send(type("Response", (), {"request_id": request.request_id, "allowed": False})())
    list(events)
