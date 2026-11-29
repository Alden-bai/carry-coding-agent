"""Tests for the commands module."""

from __future__ import annotations

import pytest

from llm_cli.commands import (
    HELP_TEXT,
    ActionKind,
    format_history,
    format_history_brief,
    format_status,
    parse_input,
)
from llm_cli.config import Settings
from llm_cli.conversation import Conversation


class TestParseInput:
    """Tests for parse_input()."""

    def test_empty_input(self):
        result = parse_input("")
        assert result.kind == ActionKind.NOOP

    def test_whitespace_only(self):
        result = parse_input("   ")
        assert result.kind == ActionKind.NOOP

    def test_normal_message(self):
        result = parse_input("Hello, how are you?")
        assert result.kind == ActionKind.MESSAGE
        assert result.text == "Hello, how are you?"

    def test_message_with_leading_trailing_space(self):
        result = parse_input("  hello  ")
        assert result.kind == ActionKind.MESSAGE
        assert result.text == "hello"

    # --- Built-in commands ---

    @pytest.mark.parametrize("cmd", ["/help", "/HELP", "/Help", "/HeLp"])
    def test_help_command(self, cmd):
        result = parse_input(cmd)
        assert result.kind == ActionKind.HELP

    @pytest.mark.parametrize("cmd", ["/clear", "/CLEAR", "/Clear"])
    def test_clear_command(self, cmd):
        result = parse_input(cmd)
        assert result.kind == ActionKind.CLEAR

    @pytest.mark.parametrize("cmd", ["/history", "/HISTORY"])
    def test_history_command(self, cmd):
        result = parse_input(cmd)
        assert result.kind == ActionKind.HISTORY

    @pytest.mark.parametrize("cmd", ["/status", "/STATUS"])
    def test_status_command(self, cmd):
        result = parse_input(cmd)
        assert result.kind == ActionKind.STATUS

    @pytest.mark.parametrize("cmd", ["/exit", "/EXIT", "/quit", "/QUIT"])
    def test_exit_command(self, cmd):
        result = parse_input(cmd)
        assert result.kind == ActionKind.EXIT

    @pytest.mark.parametrize("cmd", ["/retry", "/RETRY"])
    def test_retry_command(self, cmd):
        result = parse_input(cmd)
        assert result.kind == ActionKind.RETRY

    @pytest.mark.parametrize("cmd", ["/plan", "/PLAN"])
    def test_plan_command(self, cmd):
        result = parse_input(cmd)
        assert result.kind == ActionKind.PLAN

    @pytest.mark.parametrize("cmd", ["/do", "/DO"])
    def test_do_command(self, cmd):
        result = parse_input(cmd)
        assert result.kind == ActionKind.DO

    @pytest.mark.parametrize(
        ("cmd", "mode"),
        [
            ("/mode", ""),
            ("/mode default", "default"),
            ("/mode accept-edits", "accept_edits"),
            ("/mode accept_edits", "accept_edits"),
            ("/mode plan", "plan"),
            ("/mode yolo", "bypass_permissions"),
            ("/mode bypass-permissions", "bypass_permissions"),
        ],
    )
    def test_mode_command(self, cmd, mode):
        result = parse_input(cmd)
        assert result.kind == ActionKind.MODE
        assert result.text == mode

    # --- System command ---

    def test_system_with_text(self):
        result = parse_input("/system You are a pirate.")
        assert result.kind == ActionKind.SYSTEM
        assert result.text == "You are a pirate."

    def test_system_without_text(self):
        result = parse_input("/system")
        assert result.kind == ActionKind.SYSTEM
        assert result.text == ""

    def test_system_with_extra_spaces(self):
        result = parse_input("/system   Be helpful  ")
        assert result.kind == ActionKind.SYSTEM
        assert result.text == "Be helpful"  # trailing spaces stripped by input strip

    # --- Unknown commands ---

    def test_unknown_command(self):
        result = parse_input("/unknown")
        assert result.kind == ActionKind.UNKNOWN
        assert result.text == "/unknown"

    def test_command_case_insensitive(self):
        result = parse_input("/UNKNOWN")
        assert result.kind == ActionKind.UNKNOWN
        assert result.text == "/unknown"

    # --- Edge cases ---

    def test_slash_only(self):
        result = parse_input("/")
        assert result.kind == ActionKind.UNKNOWN
        assert result.text == "/"


class TestHelpText:
    def test_help_contains_all_commands(self):
        for cmd in [
            "/help",
            "/clear",
            "/history",
            "/status",
            "/system",
            "/retry",
            "/plan",
            "/do",
            "/mode",
            "/exit",
            "/quit",
        ]:
            assert cmd in HELP_TEXT


class TestFormatStatus:
    def test_no_api_key_in_status(self):
        settings = Settings(api_key="sk-secret-abc", model="gpt-4")
        conv = Conversation(system_prompt="S")
        text = format_status(settings, conv)
        assert "sk-secret-abc" not in text
        assert "api_key" not in text.lower()

    def test_status_contains_model(self):
        settings = Settings(api_key="sk-x", model="gpt-4-turbo")
        conv = Conversation(system_prompt="S")
        text = format_status(settings, conv)
        assert "gpt-4-turbo" in text

    def test_status_shows_truncation(self):
        settings = Settings(api_key="k", model="m")
        conv = Conversation(system_prompt="S", _max_context=2)
        for i in range(5):
            conv.add_user_message(f"Q{i}")
            conv.add_assistant_message(f"A{i}")
        text = format_status(settings, conv)
        assert "truncated" in text

    def test_status_no_truncation_initially(self):
        settings = Settings(api_key="k", model="m")
        conv = Conversation(system_prompt="S")
        text = format_status(settings, conv)
        assert "truncated" not in text


class TestFormatHistory:
    def test_format_history_with_messages(self):
        conv = Conversation(system_prompt="S")
        conv.add_user_message("Hello")
        conv.add_assistant_message("Hi there")
        text = format_history(conv)
        assert "SYSTEM" in text
        assert "YOU" in text
        assert "AI" in text
        assert "Hello" in text
        assert "Hi there" in text

    def test_format_history_system_only(self):
        conv = Conversation(system_prompt="S")
        conv.clear()
        text = format_history(conv)
        # System message is always present
        assert "SYSTEM" in text
        assert "S" in text

    def test_format_history_truncates_long_messages(self):
        conv = Conversation(system_prompt="S")
        conv.add_user_message("A" * 200)
        text = format_history(conv)
        assert len(text) < 500  # Should be truncated
        assert "..." in text

    def test_format_history_brief(self):
        conv = Conversation(system_prompt="S")
        conv.add_user_message("Q")
        conv.add_assistant_message("A")
        text = format_history_brief(conv)
        assert "system → user → assistant" in text
