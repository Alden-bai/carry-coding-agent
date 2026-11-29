"""Integration tests for tool execution coordination and UI."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator

from rich.console import Console

import llm_cli.app as app_module
import llm_cli.ui as ui
from llm_cli.app import App
from llm_cli.client import ChatCompletionResult
from llm_cli.config import Settings
from llm_cli.conversation import Conversation
from llm_cli.tool_events import ToolUseComplete
from llm_cli.tool_runner import execute_tool_calls_serially
from llm_cli.tools.registry import create_default_registry
from llm_cli.tools.result import ToolResult


class FakeStructuredClient:
    def __init__(self, result: ChatCompletionResult) -> None:
        self.result = result
        self.requests: list[list[dict[str, Any]]] = []
        self.tool_definitions: list[list[dict[str, Any]] | None] = []
        self.system_prompts: list[str | None] = []
        self.environment_contexts: list[Any] = []

    def chat_structured(
        self,
        messages,
        on_status=None,
        on_chunk=None,
        tool_definitions=None,
        system_prompt=None,
        environment_context=None,
        conversation_reminders=None,
        turn_reminders=None,
    ):
        self.requests.append(messages)
        self.tool_definitions.append(tool_definitions)
        self.system_prompts.append(system_prompt)
        self.environment_contexts.append(environment_context)
        if on_chunk and self.result.text:
            on_chunk(self.result.text)
        return self.result


@contextmanager
def fake_streaming_output() -> Iterator:
    yield lambda _chunk: None


def test_execute_tool_calls_serially_success_and_failure(tmp_path):
    (tmp_path / "a.txt").write_text("ok", encoding="utf-8")
    registry = create_default_registry(tmp_path, disabled_tools=["bash"])
    calls = [
        ToolUseComplete("call_1", "read_file", {"path": "a.txt"}),
        ToolUseComplete("call_2", "bash", {"command": "echo no"}),
    ]
    seen_start: list[str] = []
    seen_finish: list[bool] = []
    records = execute_tool_calls_serially(
        calls,
        registry,
        on_start=lambda call: seen_start.append(call.call_id),
        on_finish=lambda _call, result: seen_finish.append(result.success),
    )
    assert seen_start == ["call_1", "call_2"]
    assert seen_finish == [True, False]
    assert records[0].message.tool_call_id == "call_1"
    assert records[1].message.is_error


def test_tool_ui_capture_outputs_only_result_on_success(monkeypatch):
    console = Console(record=True, width=80, force_terminal=False)
    monkeypatch.setattr(ui, "console", console)
    call = ToolUseComplete("call_1", "bash", {"command": "echo ok", "long": "x" * 300})
    ui.display_tool_start(call)
    ui.display_tool_result(call, ToolResult.ok("bash", "hello", exit_code=0, duration_ms=2))
    ui.display_tool_result(call, ToolResult.fail("bash", "bad", exit_code=7, duration_ms=3))
    output = console.export_text()
    assert "hello" in output
    assert "bad" in output
    assert "Tool" not in output
    assert "call_1" not in output
    assert "Exit code" not in output
    assert "Traceback" not in output


def test_app_tool_call_flow_updates_conversation_and_does_not_auto_continue(tmp_path, monkeypatch):
    (tmp_path / "a.txt").write_text("from file", encoding="utf-8")
    fake_client = FakeStructuredClient(
        ChatCompletionResult(
            text="Reading now.",
            is_complete=True,
            tool_calls=[ToolUseComplete("call_1", "read_file", {"path": "a.txt"})],
            tool_errors=[],
        )
    )
    app = App()
    app.settings = Settings(api_key="sk-test", model="m", workspace_root=str(tmp_path))
    app.conversation = Conversation(system_prompt="S")
    app.client = fake_client  # type: ignore[assignment]
    app.tool_registry = create_default_registry(tmp_path)

    monkeypatch.setattr(app_module, "streaming_output", fake_streaming_output)
    monkeypatch.setattr(app_module, "show_info", lambda _text: None)
    monkeypatch.setattr(app_module, "display_tool_start", lambda _call: None)
    monkeypatch.setattr(app_module, "display_tool_result", lambda _call, _result: None)

    app._send_message("please read")

    assert len(fake_client.requests) == 1
    assert fake_client.system_prompts == ["S"]
    assert fake_client.environment_contexts[0].cwd == str(tmp_path)
    assert fake_client.requests[0] == [
        {"role": "system", "content": "S"},
        {"role": "user", "content": "please read"},
    ]
    assert fake_client.tool_definitions[0][0]["name"] == "glob"
    api_messages = app.conversation.as_api_messages()
    assert all("Tool use rules" not in str(message.get("content")) for message in api_messages)
    assert api_messages[-1]["role"] == "tool"
    assert "from file" in api_messages[-1]["content"]


def test_app_unknown_tool_failure_is_saved(tmp_path, monkeypatch):
    fake_client = FakeStructuredClient(
        ChatCompletionResult(
            text="",
            is_complete=True,
            tool_calls=[ToolUseComplete("call_missing", "missing", {})],
            tool_errors=[],
        )
    )
    app = App()
    app.settings = Settings(api_key="sk-test", model="m", workspace_root=str(tmp_path))
    app.conversation = Conversation(system_prompt="S")
    app.client = fake_client  # type: ignore[assignment]
    app.tool_registry = create_default_registry(tmp_path)

    monkeypatch.setattr(app_module, "streaming_output", fake_streaming_output)
    monkeypatch.setattr(app_module, "show_info", lambda _text: None)
    monkeypatch.setattr(app_module, "display_tool_start", lambda _call: None)
    monkeypatch.setattr(app_module, "display_tool_result", lambda _call, _result: None)

    app._send_message("call missing")

    api_messages = app.conversation.as_api_messages()
    assert api_messages[-1]["role"] == "tool"
    assert '"success": false' in api_messages[-1]["content"]
    assert "Tool not found" in api_messages[-1]["content"]
