"""Tests for the REPL orchestration layer."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

import pytest

import llm_cli.app as app_module
from llm_cli.agent_config import AgentConfig
from llm_cli.app import App
from llm_cli.config import Settings
from llm_cli.conversation import Conversation
from llm_cli.errors import ServerError


class FakeClient:
    def __init__(self, responses: list[list[str] | Exception]) -> None:
        self.responses = responses
        self.requests: list[list[dict[str, str]]] = []

    def chat(  # noqa: ANN001
        self,
        messages,
        on_status=None,
        on_chunk=None,
        system_prompt=None,
        environment_context=None,
        conversation_reminders=None,
        turn_reminders=None,
    ):
        self.requests.append([dict(message) for message in messages])
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        for chunk in response:
            if on_chunk:
                on_chunk(chunk)
        return "".join(response), True


class HybridFakeClient(FakeClient):
    def stream_chat_events(self, *args, **kwargs):  # noqa: ANN002, ANN003
        raise AssertionError("Agent stream path should not be used")


@contextmanager
def fake_streaming_output() -> Iterator:
    yield lambda _chunk: None


def _make_app(fake_client: FakeClient) -> App:
    app = App()
    app.settings = Settings(api_key="sk-test", model="test-model")
    app.conversation = Conversation(system_prompt="S")
    app.client = fake_client  # type: ignore[assignment]
    app._running = True
    return app


def _patch_ui(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_module, "streaming_output", fake_streaming_output)
    monkeypatch.setattr(app_module, "show_info", lambda _text: None)
    monkeypatch.setattr(app_module, "show_warning", lambda _text: None)
    monkeypatch.setattr(app_module, "show_error", lambda _text: None)
    monkeypatch.setattr(app_module, "show_success", lambda _text: None)
    monkeypatch.setattr(app_module, "display_help", lambda: None)
    monkeypatch.setattr(app_module, "display_history", lambda _conversation: None)
    monkeypatch.setattr(app_module, "display_status", lambda _settings, _conversation: None)
    monkeypatch.setattr(app_module, "display_system_usage", lambda: None)
    monkeypatch.setattr(app_module, "display_unknown_command", lambda _cmd: None)


def _patch_inputs(monkeypatch: pytest.MonkeyPatch, inputs: list[str]) -> None:
    iterator = iter(inputs)

    def fake_input(_prompt: str) -> str:
        try:
            return next(iterator)
        except StopIteration as exc:
            raise EOFError from exc

    monkeypatch.setattr(app_module.console, "input", fake_input)


def test_repl_runs_multiple_turns_and_carries_history(monkeypatch):
    _patch_ui(monkeypatch)
    _patch_inputs(monkeypatch, ["hello", "follow up", "/exit"])
    fake_client = FakeClient([["hi"], ["second"]])
    app = _make_app(fake_client)

    app._repl()

    assert [message.role for message in app.conversation.messages] == [
        "system",
        "user",
        "assistant",
        "user",
        "assistant",
    ]
    assert fake_client.requests[0] == [
        {"role": "system", "content": "S"},
        {"role": "user", "content": "hello"},
    ]
    assert fake_client.requests[1] == [
        {"role": "system", "content": "S"},
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "hi"},
        {"role": "user", "content": "follow up"},
    ]


def test_repl_failure_rolls_back_user_and_retry_succeeds(monkeypatch):
    _patch_ui(monkeypatch)
    _patch_inputs(monkeypatch, ["bad request", "/retry", "/exit"])
    fake_client = FakeClient([ServerError("boom"), ["recovered"]])
    app = _make_app(fake_client)

    app._repl()

    assert [message.role for message in app.conversation.messages] == [
        "system",
        "user",
        "assistant",
    ]
    assert app.conversation.messages[1].content == "bad request"
    assert app.conversation.messages[2].content == "recovered"
    assert len(fake_client.requests) == 2


def test_unknown_command_is_not_sent_to_client(monkeypatch):
    _patch_ui(monkeypatch)
    _patch_inputs(monkeypatch, ["/does-not-exist", "/exit"])
    fake_client = FakeClient([["should not be used"]])
    app = _make_app(fake_client)

    app._repl()

    assert fake_client.requests == []
    assert app.conversation.user_assistant_count == 0


def test_agent_disabled_uses_plain_chat_even_when_stream_events_exist(monkeypatch):
    _patch_ui(monkeypatch)
    _patch_inputs(monkeypatch, ["你是谁", "/exit"])
    fake_client = HybridFakeClient([["我是普通聊天回复"]])
    app = _make_app(fake_client)
    app.settings = Settings(
        api_key="sk-test",
        model="test-model",
        agent=AgentConfig(enabled=False),
    )

    app._repl()

    assert len(fake_client.requests) == 1
    assert app.conversation.messages[-1].content == "我是普通聊天回复"
