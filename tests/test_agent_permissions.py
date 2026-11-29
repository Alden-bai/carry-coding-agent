"""Agent integration tests for permission HITL behavior."""

from __future__ import annotations

import json
from pathlib import Path

from llm_cli.agent import Agent
from llm_cli.agent_config import AgentConfig
from llm_cli.agent_events import (
    AgentCompleted,
    AgentFailed,
    PermissionRequested,
    PermissionResolved,
)
from llm_cli.conversation import Conversation
from llm_cli.model_stream import ModelTextDelta
from llm_cli.permissions.checker import PermissionChecker
from llm_cli.permissions.models import PermissionMode, PermissionResponse
from llm_cli.tools.registry import create_default_registry
from tests.test_agent_loop import FakeStreamClient, _response, _tool_delta, _tool_response


def _agent(tmp_path: Path, client: FakeStreamClient) -> Agent:
    registry = create_default_registry(tmp_path)
    return Agent(
        client=client,
        registry=registry,
        config=AgentConfig(max_iterations=3, default_mode="default"),
        conversation=Conversation(system_prompt="S"),
        permission_checker=PermissionChecker(
            registry=registry,
            workspace_root=str(tmp_path),
            mode=PermissionMode.DEFAULT,
        ),
    )


def test_agent_permission_send_allows_once(tmp_path: Path) -> None:
    client = FakeStreamClient(
        [
            _tool_response(
                _tool_delta(0, "call_1", "write_file", '{"path":"a.txt","content":"x"}')
            ),
            _response(ModelTextDelta("done")),
        ]
    )
    agent = _agent(tmp_path, client)
    events = agent.run("write")
    request = next(event for event in events if isinstance(event, PermissionRequested))
    assert request.tool_name == "write_file"
    resolved = events.send(PermissionResponse(request.request_id, True))
    assert isinstance(resolved, PermissionResolved)
    rest = list(events)
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "x"
    assert isinstance(rest[-1], AgentCompleted)


def test_agent_permission_denial_writes_tool_result(tmp_path: Path) -> None:
    client = FakeStreamClient(
        [
            _tool_response(_tool_delta(0, "call_1", "bash", '{"command":"echo ok"}')),
            _response(ModelTextDelta("alternative")),
        ]
    )
    agent = _agent(tmp_path, client)
    events = agent.run("run")
    request = next(event for event in events if isinstance(event, PermissionRequested))
    resolved = events.send(PermissionResponse(request.request_id, False))
    assert isinstance(resolved, PermissionResolved)
    list(events)
    payload = json.loads(agent._conversation.as_api_messages()[3]["content"])  # noqa: SLF001
    assert payload["metadata"]["error_code"] == "permission_denied"
    assert payload["metadata"]["reason_code"] == "user_denied"


def test_agent_permission_request_id_mismatch_fails_closed(tmp_path: Path) -> None:
    client = FakeStreamClient(
        [_tool_response(_tool_delta(0, "call_1", "bash", '{"command":"echo ok"}'))]
    )
    agent = _agent(tmp_path, client)
    events = agent.run("run")
    request = next(event for event in events if isinstance(event, PermissionRequested))
    failed = events.send(PermissionResponse(request.request_id + "-wrong", True))
    assert isinstance(failed, AgentFailed)
    assert "request_id" in failed.message


def test_agent_session_allow_applies_only_to_same_tool_and_path(tmp_path: Path) -> None:
    client = FakeStreamClient(
        [
            _tool_response(
                _tool_delta(0, "call_1", "write_file", '{"path":"a.txt","content":"x"}'),
            ),
            _tool_response(
                _tool_delta(
                    0,
                    "call_2",
                    "write_file",
                    '{"path":"a.txt","content":"y","overwrite":true}',
                ),
                _tool_delta(1, "call_3", "write_file", '{"path":"b.txt","content":"z"}'),
            ),
            _response(ModelTextDelta("done")),
        ]
    )
    agent = _agent(tmp_path, client)
    events = agent.run("write")

    first = next(event for event in events if isinstance(event, PermissionRequested))
    assert first.tool_call_id == "call_1"
    events.send(PermissionResponse(first.request_id, True, remember_for_session=True))
    second = next(event for event in events if isinstance(event, PermissionRequested))

    assert second.tool_call_id == "call_3"
    events.send(PermissionResponse(second.request_id, False))
    list(events)
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "y"
    assert not (tmp_path / "b.txt").exists()


def test_agent_mixed_denied_ask_allowed_batch_preserves_independent_calls(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("ok", encoding="utf-8")
    client = FakeStreamClient(
        [
            _tool_response(
                _tool_delta(0, "read", "read_file", '{"path":"a.txt"}'),
                _tool_delta(1, "bad", "bash", '{"command":"rm -rf /"}'),
                _tool_delta(2, "ask", "bash", '{"command":"echo ok"}'),
            ),
            _response(ModelTextDelta("done")),
        ]
    )
    agent = _agent(tmp_path, client)
    events = agent.run("mixed")
    request = next(event for event in events if isinstance(event, PermissionRequested))
    assert request.tool_call_id == "ask"
    resolved = events.send(PermissionResponse(request.request_id, False))
    assert isinstance(resolved, PermissionResolved)
    list(events)
    messages = agent._conversation.as_api_messages()  # noqa: SLF001
    content = "\n".join(message["content"] for message in messages if message["role"] == "tool")
    assert "ok" in content
    assert "dangerous_command_blocked" in content
    assert "user_denied" in content


def test_agent_hard_deny_does_not_emit_permission_request(tmp_path: Path) -> None:
    client = FakeStreamClient(
        [
            _tool_response(_tool_delta(0, "bad", "bash", '{"command":"rm -rf /"}')),
            _response(ModelTextDelta("done")),
        ]
    )
    agent = _agent(tmp_path, client)

    events = list(agent.run("danger"))

    assert not any(isinstance(event, PermissionRequested) for event in events)
    messages = agent._conversation.as_api_messages()  # noqa: SLF001
    content = "\n".join(message["content"] for message in messages if message["role"] == "tool")
    assert "dangerous_command_blocked" in content
