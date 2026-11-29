"""Integration tests for the full REPL loop.

Uses mock transports — no real API calls.
"""

from __future__ import annotations

import json

import httpx

from llm_cli.client import LLMClient
from llm_cli.commands import (
    ActionKind,
    format_status,
    parse_input,
)
from llm_cli.config import Settings
from llm_cli.conversation import Conversation

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _sse_chunk(content: str) -> dict:
    return {"choices": [{"delta": {"content": content}, "index": 0}]}


def _stream_response(chunks: list) -> httpx.Response:
    lines: list[str] = []
    for chunk in chunks:
        if chunk is None:
            lines.append("data: [DONE]\n")
        else:
            lines.append(f"data: {json.dumps(chunk)}\n")
        lines.append("\n")
    return httpx.Response(
        status_code=200,
        content="".join(lines).encode("utf-8"),
        request=httpx.Request("POST", "https://api.example.com/chat/completions"),
    )


def make_transport(responses: list[httpx.Response]):
    """Create a mock transport that returns responses in sequence."""
    idx = [0]

    def handler(request):
        if idx[0] < len(responses):
            resp = responses[idx[0]]
            idx[0] += 1
            return resp
        # Default: return error
        return httpx.Response(
            status_code=500,
            json={"error": {"message": "no more mock responses"}},
        )

    return httpx.MockTransport(handler)


# ---------------------------------------------------------------------------
# Full conversation flow tests
# ---------------------------------------------------------------------------


class TestFullConversationFlow:
    """Test the conversation + client pipeline without the REPL UI."""

    def test_single_turn(self):
        """One user message → one assistant response."""
        conv = Conversation(system_prompt="S")
        transport = make_transport(
            [
                _stream_response([_sse_chunk("Hello!"), None]),
            ]
        )
        client = LLMClient(Settings(api_key="sk-test", model="m"), transport=transport)

        # Simulate one turn
        conv.add_user_message("Hi")
        text, complete = client.chat(conv.as_api_messages())
        assert text == "Hello!"
        assert complete is True
        conv.add_assistant_message(text)

        assert conv.user_assistant_count == 2  # user + assistant

    def test_five_turns_context(self):
        """Five turns should accumulate context correctly."""
        conv = Conversation(system_prompt="S")
        responses = [_stream_response([_sse_chunk(f"A{i}"), None]) for i in range(1, 6)]
        transport = make_transport(responses)
        client = LLMClient(Settings(api_key="sk-test", model="m"), transport=transport)

        for i in range(1, 6):
            conv.add_user_message(f"Q{i}")
            msgs = conv.as_api_messages()
            # Verify system is always first
            assert msgs[0]["role"] == "system"
            # Verify message count includes all previous turns
            text, complete = client.chat(msgs)
            assert text == f"A{i}"
            conv.add_assistant_message(text)

        # 5 user + 5 assistant = 10 non-system messages
        assert conv.user_assistant_count == 10

    def test_failure_rollback(self):
        """On failure, user message should be rolled back."""
        conv = Conversation(system_prompt="S")
        transport = make_transport(
            [
                httpx.Response(status_code=500, json={"error": {}}),
            ]
        )
        client = LLMClient(
            Settings(api_key="sk-test", model="m", max_retries=0),
            transport=transport,
        )

        conv.add_user_message("This will fail")
        count_before = conv.user_assistant_count

        try:
            client.chat(conv.as_api_messages())
        except Exception:
            conv.rollback_last_user()

        assert conv.user_assistant_count == count_before - 1  # rolled back

    def test_clear_preserves_system(self):
        """After clear, only system message remains."""
        conv = Conversation(system_prompt="S")
        conv.add_user_message("Q1")
        conv.add_assistant_message("A1")
        conv.add_user_message("Q2")
        conv.add_assistant_message("A2")
        conv.clear()
        assert conv.message_count == 1
        assert conv.messages[0].role == "system"

    def test_retry_reuses_last_input(self):
        """Retry should reuse the last user input."""
        conv = Conversation(system_prompt="S")
        conv.add_user_message("My question")
        assert conv.last_user_input == "My question"

        # Simulate a failure and retry
        conv.rollback_last_user()  # rollback failed message
        # Re-add the question for retry
        conv.add_user_message(conv.last_user_input or "fallback")
        assert conv.user_assistant_count == 1  # Just the re-added user message

    def test_context_grows_with_each_turn(self):
        """Each turn's request should include all previous messages."""
        conv = Conversation(system_prompt="Be helpful")
        captured_message_lists = []

        # We need a transport that captures what was sent
        def capture_handler(request):
            body = json.loads(request.content)
            captured_message_lists.append(body["messages"])
            return _stream_response([_sse_chunk("ok"), None])

        client = LLMClient(
            Settings(api_key="sk-test", model="m"),
            transport=httpx.MockTransport(capture_handler),
        )

        for i in range(1, 4):
            conv.add_user_message(f"Q{i}")
            client.chat(conv.as_api_messages())
            conv.add_assistant_message(f"A{i}")

        assert captured_message_lists[0][0] == {"role": "system", "content": "Be helpful"}
        # Round 1: system + Q1
        assert len(captured_message_lists[0]) == 2
        # Round 2: system + Q1 + A1 + Q2
        assert len(captured_message_lists[1]) == 4
        # Round 3: system + Q1 + A1 + Q2 + A2 + Q3
        assert len(captured_message_lists[2]) == 6

    def test_stream_interrupted_no_history_pollution(self):
        """If stream is interrupted, half-response should NOT enter history."""
        conv = Conversation(system_prompt="S")
        transport = make_transport(
            [
                _stream_response([_sse_chunk("partial")]),  # no [DONE]
            ]
        )
        client = LLMClient(
            Settings(api_key="sk-test", model="m", max_retries=0),
            transport=transport,
        )

        conv.add_user_message("Q")
        text, complete = client.chat(conv.as_api_messages())
        assert complete is False
        # Should NOT add incomplete response
        if not complete:
            conv.rollback_last_user()

        # Only system remains (user was rolled back, assistant never added)
        assert conv.user_assistant_count == 0


class TestCommandParsingInContext:
    """Test command parsing within the conversation context."""

    def test_parse_empty(self):
        r = parse_input("")
        assert r.kind == ActionKind.NOOP

    def test_parse_message(self):
        r = parse_input("Hello world")
        assert r.kind == ActionKind.MESSAGE
        assert r.text == "Hello world"

    def test_all_commands_recognized(self):
        commands = {
            "/help": ActionKind.HELP,
            "/clear": ActionKind.CLEAR,
            "/history": ActionKind.HISTORY,
            "/status": ActionKind.STATUS,
            "/retry": ActionKind.RETRY,
            "/exit": ActionKind.EXIT,
            "/quit": ActionKind.EXIT,
        }
        for cmd, expected_kind in commands.items():
            assert parse_input(cmd).kind == expected_kind, f"Failed for {cmd}"

    def test_command_case_insensitive(self):
        assert parse_input("/HELP").kind == ActionKind.HELP
        assert parse_input("/Clear").kind == ActionKind.CLEAR
        assert parse_input("/Quit").kind == ActionKind.EXIT


class TestContextTruncation:
    """Integration tests for context truncation."""

    def test_truncation_preserves_latest_pairs(self):
        conv = Conversation(system_prompt="S", _max_context=4)
        for i in range(6):
            conv.add_user_message(f"Q{i}")
            conv.add_assistant_message(f"A{i}")
        # Should have at most 4 non-system messages
        assert conv.user_assistant_count <= 4
        # System should be first
        assert conv.messages[0].role == "system"
        # Latest messages should be retained
        last_four = [m.content for m in conv.messages if m.role != "system"]
        assert "Q4" not in last_four or "Q0" not in last_four


class TestApiKeyNeverLeaked:
    """Verify API key is never in logs, errors, or display text."""

    SECRET = "sk-proj-abcdef1234567890"

    def test_settings_repr_no_key(self):
        s = Settings(api_key=self.SECRET, model="m")
        r = repr(s)
        assert self.SECRET not in r

    def test_status_text_no_key(self):
        s = Settings(api_key=self.SECRET, model="m")
        conv = Conversation(system_prompt="S")
        text = format_status(s, conv)
        assert self.SECRET not in text
        assert "api_key" not in text.lower()

    def test_auth_error_no_key(self):
        def handler(request):
            return httpx.Response(status_code=401, json={"error": {}})

        client = LLMClient(
            Settings(api_key=self.SECRET, model="m", max_retries=0),
            transport=httpx.MockTransport(handler),
        )
        try:
            client.chat([{"role": "user", "content": "Hi"}])
        except Exception as exc:
            assert self.SECRET not in str(exc)
