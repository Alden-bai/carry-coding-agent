"""Tests for terminal UI helpers.

These tests use Rich's recording console and do not touch the network.
"""

from __future__ import annotations

from rich.console import Console

import llm_cli.ui as ui
from llm_cli.config import Settings
from llm_cli.conversation import Conversation


def _recording_console(width: int = 80) -> Console:
    return Console(record=True, width=width, force_terminal=False)


def test_welcome_shows_safe_startup_info(monkeypatch):
    console = _recording_console(width=50)
    monkeypatch.setattr(ui, "console", console)
    settings = Settings(api_key="sk-secret-startup", model="test-model")

    ui.show_welcome(settings)

    output = console.export_text()
    assert "LLM Terminal Chat" in output
    assert "test-model" in output
    assert "/help" in output
    assert "sk-secret-startup" not in output


def test_status_does_not_show_api_key(monkeypatch):
    console = _recording_console()
    monkeypatch.setattr(ui, "console", console)
    settings = Settings(api_key="sk-secret-status", model="test-model")
    conversation = Conversation(system_prompt="S")

    ui.display_status(settings, conversation)

    output = console.export_text()
    assert "test-model" in output
    assert "sk-secret-status" not in output


def test_help_contains_all_commands(monkeypatch):
    console = _recording_console()
    monkeypatch.setattr(ui, "console", console)

    ui.display_help()

    output = console.export_text()
    for command in ("/help", "/clear", "/history", "/status", "/system", "/retry", "/exit"):
        assert command in output


def test_streaming_output_renders_chunks_and_newline(monkeypatch):
    console = _recording_console(width=40)
    monkeypatch.setattr(ui, "console", console)

    with ui.streaming_output() as on_chunk:
        on_chunk("你好")
        on_chunk(" world")

    output = console.export_text()
    assert "你好 world" in output


def test_narrow_terminal_output_does_not_raise(monkeypatch):
    console = _recording_console(width=20)
    monkeypatch.setattr(ui, "console", console)
    settings = Settings(api_key="sk-secret-narrow", model="very-long-model-name")
    conversation = Conversation(system_prompt="S")
    conversation.add_user_message("A" * 200)

    ui.show_welcome(settings)
    ui.display_history(conversation)
    ui.show_error("Something went wrong")

    output = console.export_text()
    assert "very-long-model-" in output
    assert "name" in output
    assert "sk-secret-narrow" not in output
