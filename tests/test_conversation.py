"""Tests for the conversation module."""

from __future__ import annotations

import pytest

from llm_cli.conversation import Conversation, Message


class TestMessage:
    def test_create_message(self):
        m = Message(role="user", content="hello")
        assert m.role == "user"
        assert m.content == "hello"

    def test_message_is_frozen(self):
        m = Message(role="user", content="hello")
        with pytest.raises(Exception):
            m.role = "assistant"  # type: ignore[misc]

    def test_invalid_role_rejected(self):
        with pytest.raises(ValueError, match="Unsupported message role"):
            Message(role="tool", content="hello")  # type: ignore[arg-type]

    def test_non_string_content_rejected(self):
        with pytest.raises(TypeError, match="content"):
            Message(role="user", content=123)  # type: ignore[arg-type]


class TestConversationInit:
    def test_init_with_system_prompt(self):
        conv = Conversation(system_prompt="You are helpful.")
        assert conv.system_prompt == "You are helpful."
        assert conv.message_count == 1
        assert conv.messages[0].role == "system"
        assert conv.messages[0].content == "You are helpful."

    def test_init_default_max_context(self):
        conv = Conversation(system_prompt="Hi")
        assert conv.user_assistant_count == 0

    def test_init_with_custom_max_context(self):
        conv = Conversation(system_prompt="Hi", _max_context=10)
        assert len(conv.messages) == 1  # system only


class TestAddMessages:
    def test_add_user_message(self):
        conv = Conversation(system_prompt="S")
        conv.add_user_message("Hello")
        assert conv.user_assistant_count == 1
        assert conv.messages[1].role == "user"
        assert conv.messages[1].content == "Hello"

    def test_add_empty_user_message(self):
        conv = Conversation(system_prompt="S")
        conv.add_user_message("   ")
        assert conv.user_assistant_count == 0

    def test_add_assistant_message(self):
        conv = Conversation(system_prompt="S")
        conv.add_user_message("Q")
        conv.add_assistant_message("A")
        assert conv.user_assistant_count == 2
        assert conv.messages[2].role == "assistant"
        assert conv.messages[2].content == "A"

    def test_add_empty_assistant_message(self):
        conv = Conversation(system_prompt="S")
        conv.add_assistant_message("")
        assert conv.user_assistant_count == 0

    def test_add_blank_assistant_message(self):
        conv = Conversation(system_prompt="S")
        conv.add_assistant_message("   ")
        assert conv.user_assistant_count == 0

    def test_multiple_rounds_message_order(self):
        conv = Conversation(system_prompt="S")
        conv.add_user_message("Q1")
        conv.add_assistant_message("A1")
        conv.add_user_message("Q2")
        conv.add_assistant_message("A2")

        roles = [m.role for m in conv.messages]
        assert roles == ["system", "user", "assistant", "user", "assistant"]

    def test_last_user_input_tracked(self):
        conv = Conversation(system_prompt="S")
        assert conv.last_user_input is None
        conv.add_user_message("Hello")
        assert conv.last_user_input == "Hello"
        conv.add_user_message("World")
        assert conv.last_user_input == "World"


class TestClear:
    def test_clear_preserves_system(self):
        conv = Conversation(system_prompt="Original")
        conv.add_user_message("Q")
        conv.add_assistant_message("A")
        conv.clear()
        assert conv.message_count == 1
        assert conv.messages[0].role == "system"
        assert conv.messages[0].content == "Original"

    def test_clear_resets_last_input(self):
        conv = Conversation(system_prompt="S")
        conv.add_user_message("Hello")
        conv.clear()
        assert conv.last_user_input is None


class TestSystemPrompt:
    def test_set_system_prompt(self):
        conv = Conversation(system_prompt="Old")
        conv.add_user_message("Q")
        conv.add_assistant_message("A")
        conv.set_system_prompt("New prompt")
        assert conv.system_prompt == "New prompt"
        assert conv.message_count == 1
        assert conv.messages[0].content == "New prompt"
        assert conv.last_user_input is None

    def test_set_system_prompt_resets_truncation_flag(self):
        conv = Conversation(system_prompt="S", _max_context=4)
        # Add enough messages to trigger truncation
        for i in range(5):
            conv.add_user_message(f"Q{i}")
            conv.add_assistant_message(f"A{i}")
        assert conv.was_truncated
        conv.set_system_prompt("New")
        assert not conv.was_truncated


class TestAsApiMessages:
    def test_as_api_messages(self):
        conv = Conversation(system_prompt="S")
        conv.add_user_message("Q")
        conv.add_assistant_message("A")
        api_msgs = conv.as_api_messages()
        assert api_msgs == [
            {"role": "system", "content": "S"},
            {"role": "user", "content": "Q"},
            {"role": "assistant", "content": "A"},
        ]


class TestContextTruncation:
    def test_truncation_triggers_at_limit(self):
        conv = Conversation(system_prompt="S", _max_context=2)
        conv.add_user_message("Q1")
        conv.add_assistant_message("A1")  # 2 non-system
        conv.add_user_message("Q2")
        conv.add_assistant_message("A2")  # 4 non-system → trim
        assert conv.user_assistant_count <= 2
        # Latest pair should still be present
        assert conv.messages[-2].content == "Q2"
        assert conv.messages[-1].content == "A2"

    def test_truncation_preserves_system(self):
        conv = Conversation(system_prompt="S", _max_context=2)
        for i in range(10):
            conv.add_user_message(f"Q{i}")
            conv.add_assistant_message(f"A{i}")
        assert conv.messages[0].role == "system"
        assert conv.messages[0].content == "S"

    def test_truncation_sets_flag(self):
        conv = Conversation(system_prompt="S", _max_context=2)
        for i in range(5):
            conv.add_user_message(f"Q{i}")
            conv.add_assistant_message(f"A{i}")
        assert conv.was_truncated

    def test_no_truncation_without_flag_initially(self):
        conv = Conversation(system_prompt="S")
        assert not conv.was_truncated


class TestRollback:
    def test_rollback_removes_last_user(self):
        conv = Conversation(system_prompt="S")
        conv.add_user_message("Q1")
        conv.add_assistant_message("A1")
        conv.add_user_message("Q2")
        removed = conv.rollback_last_user()
        assert removed == "Q2"
        # Only system, Q1, A1 remain
        roles = [m.role for m in conv.messages]
        assert roles == ["system", "user", "assistant"]

    def test_rollback_without_user_returns_none(self):
        conv = Conversation(system_prompt="S")
        removed = conv.rollback_last_user()
        assert removed is None

    def test_rollback_after_clear(self):
        conv = Conversation(system_prompt="S")
        conv.add_user_message("Q")
        conv.clear()
        removed = conv.rollback_last_user()
        assert removed is None


class TestRetry:
    def test_retry_reuses_last_input(self):
        conv = Conversation(system_prompt="S")
        conv.add_user_message("My question")
        assert conv.last_user_input == "My question"

    def test_no_retry_when_empty(self):
        conv = Conversation(system_prompt="S")
        assert conv.last_user_input is None
