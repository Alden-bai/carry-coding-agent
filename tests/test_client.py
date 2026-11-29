"""Tests for the API client module.

All tests use httpx.MockTransport — no real API calls are made.
"""

from __future__ import annotations

import json

import httpx
import pytest

from llm_cli.client import LLMClient, _backoff_delay, _is_retryable
from llm_cli.config import Settings
from llm_cli.errors import (
    APIRequestError,
    AuthenticationError,
    NetworkError,
    ProtocolError,
    RateLimitError,
    ServerError,
    TimeoutError,
)
from llm_cli.model_stream import ModelResponseCompleted, ModelResponseStarted, ModelTextDelta

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def make_settings(**kwargs) -> Settings:
    defaults = {
        "api_key": "sk-test-key",
        "model": "test-model",
        "base_url": "https://api.example.com",
        "max_retries": 0,
    }
    defaults.update(kwargs)
    return Settings(**defaults)


def _sse_event(data: dict | str | None) -> str:
    """Build an SSE data line."""
    if data is None:
        return "data: [DONE]"
    if isinstance(data, dict):
        return f"data: {json.dumps(data)}"
    return f"data: {data}"


def _sse_chunk(content: str, finish_reason: str | None = None) -> dict:
    """Build a single streaming delta event."""
    chunk: dict = {
        "choices": [{"delta": {"content": content}, "index": 0}],
    }
    if finish_reason:
        chunk["choices"][0]["finish_reason"] = finish_reason
    return chunk


def _mock_transport(handler) -> httpx.MockTransport:
    """Create a MockTransport from a handler function."""
    return httpx.MockTransport(handler)


def _stream_response(chunks: list[dict | None], status_code: int = 200) -> httpx.Response:
    """Build a streaming SSE response from a list of chunk dicts.

    None in the list produces [DONE].
    """
    lines: list[str] = []
    for chunk in chunks:
        if chunk is None:
            lines.append("data: [DONE]\n")
        else:
            lines.append(_sse_event(chunk) + "\n")
        lines.append("\n")  # SSE blank line separator

    content = "".join(lines).encode("utf-8")

    return httpx.Response(
        status_code=status_code,
        content=content,
        request=httpx.Request("POST", "https://api.example.com/chat/completions"),
    )


# ---------------------------------------------------------------------------
# Streaming tests
# ---------------------------------------------------------------------------


class TestStreamingSuccess:
    def test_single_chunk(self):
        response = _stream_response([_sse_chunk("Hello"), None])

        def handler(request):
            return response

        client = LLMClient(make_settings(), transport=_mock_transport(handler))
        text, complete = client.chat([{"role": "user", "content": "Hi"}])
        assert text == "Hello"
        assert complete is True

    def test_multiple_chunks(self):
        response = _stream_response(
            [_sse_chunk("Hello"), _sse_chunk(" "), _sse_chunk("World!"), None]
        )

        def handler(request):
            return response

        client = LLMClient(make_settings(), transport=_mock_transport(handler))
        text, complete = client.chat([{"role": "user", "content": "Hi"}])
        assert text == "Hello World!"
        assert complete is True

    def test_streaming_chunk_callback_receives_each_text_delta(self):
        response = _stream_response(
            [_sse_chunk("Hello"), _sse_chunk(" "), _sse_chunk("World!"), None]
        )

        def handler(request):
            return response

        chunks: list[str] = []
        client = LLMClient(make_settings(), transport=_mock_transport(handler))
        text, complete = client.chat(
            [{"role": "user", "content": "Hi"}],
            on_chunk=chunks.append,
        )
        assert chunks == ["Hello", " ", "World!"]
        assert text == "Hello World!"
        assert complete is True

    def test_stream_chat_events_uses_mock_transport(self):
        response = _stream_response([_sse_chunk("Hello"), _sse_chunk("!"), None])

        def handler(request):
            return response

        client = LLMClient(make_settings(), transport=_mock_transport(handler))
        events = list(client.stream_chat_events([{"role": "user", "content": "Hi"}]))
        assert isinstance(events[0], ModelResponseStarted)
        assert [event.text for event in events if isinstance(event, ModelTextDelta)] == [
            "Hello",
            "!",
        ]
        assert isinstance(events[-1], ModelResponseCompleted)
        assert events[-1].is_complete is True

    def test_empty_delta(self):
        """Chunks with empty content should be skipped."""
        chunks = [
            {"choices": [{"delta": {}, "index": 0}]},
            _sse_chunk("real text"),
            {"choices": [{"delta": {"content": ""}, "index": 0}]},
            None,
        ]
        response = _stream_response(chunks)

        def handler(request):
            return response

        client = LLMClient(make_settings(), transport=_mock_transport(handler))
        text, complete = client.chat([{"role": "user", "content": "Hi"}])
        assert text == "real text"

    def test_no_choices(self):
        """Chunks with no choices should be skipped."""
        chunks: list = [
            {},
            _sse_chunk("text"),
            None,
        ]
        response = _stream_response(chunks)

        def handler(request):
            return response

        client = LLMClient(make_settings(), transport=_mock_transport(handler))
        text, complete = client.chat([{"role": "user", "content": "Hi"}])
        assert text == "text"

    def test_unicode_and_chinese(self):
        response = _stream_response(
            [_sse_chunk("你好"), _sse_chunk("世界"), _sse_chunk("🌍"), None]
        )

        def handler(request):
            return response

        client = LLMClient(make_settings(), transport=_mock_transport(handler))
        text, complete = client.chat([{"role": "user", "content": "Hi"}])
        assert text == "你好世界🌍"
        assert complete is True

    def test_no_done_marker_but_has_content(self):
        """Stream ends without [DONE] but produced content."""
        response = _stream_response([_sse_chunk("partial")])

        def handler(request):
            return response

        client = LLMClient(make_settings(), transport=_mock_transport(handler))
        text, complete = client.chat([{"role": "user", "content": "Hi"}])
        assert text == "partial"
        assert complete is False


class TestStreamingErrors:
    def test_done_without_content(self):
        """Stream ends immediately with [DONE] and no content."""
        response = _stream_response([None])

        def handler(request):
            return response

        client = LLMClient(make_settings(), transport=_mock_transport(handler))
        with pytest.raises(ProtocolError):
            client.chat([{"role": "user", "content": "Hi"}])

    def test_invalid_json_in_stream(self):
        """Invalid JSON in stream should be skipped, not crash."""

        def handler(request):
            return httpx.Response(
                status_code=200,
                content=b"data: {invalid json}\n\n"
                b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\n'
                b"data: [DONE]\n\n",
                request=httpx.Request("POST", "https://api.example.com/chat/completions"),
            )

        client = LLMClient(make_settings(), transport=_mock_transport(handler))
        text, complete = client.chat([{"role": "user", "content": "Hi"}])
        assert text == "ok"

    def test_sse_comment_lines_ignored(self):
        """SSE comment lines (starting with :) should be skipped."""
        content = (
            b": comment line\n\n"
            b'data: {"choices":[{"delta":{"content":"text"}}]}\n\n'
            b"data: [DONE]\n\n"
        )

        def handler(request):
            return httpx.Response(
                status_code=200,
                content=content,
                request=httpx.Request("POST", "https://api.example.com/chat/completions"),
            )

        client = LLMClient(make_settings(), transport=_mock_transport(handler))
        text, complete = client.chat([{"role": "user", "content": "Hi"}])
        assert text == "text"


# ---------------------------------------------------------------------------
# Non-streaming tests
# ---------------------------------------------------------------------------


class TestNonStreaming:
    def test_successful_nonstream(self):
        def handler(request):
            return httpx.Response(
                status_code=200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": "Hello from non-stream!",
                                "role": "assistant",
                            }
                        }
                    ]
                },
            )

        client = LLMClient(make_settings(), transport=_mock_transport(handler))
        text = client.chat_nonstream([{"role": "user", "content": "Hi"}])
        assert text == "Hello from non-stream!"

    def test_missing_choices(self):
        def handler(request):
            return httpx.Response(status_code=200, json={})

        client = LLMClient(make_settings(), transport=_mock_transport(handler))
        with pytest.raises(ProtocolError):
            client.chat_nonstream([{"role": "user", "content": "Hi"}])

    def test_empty_choices(self):
        def handler(request):
            return httpx.Response(status_code=200, json={"choices": []})

        client = LLMClient(make_settings(), transport=_mock_transport(handler))
        with pytest.raises(ProtocolError):
            client.chat_nonstream([{"role": "user", "content": "Hi"}])

    def test_non_json_response(self):
        def handler(request):
            return httpx.Response(status_code=200, content=b"not json")

        client = LLMClient(make_settings(), transport=_mock_transport(handler))
        with pytest.raises(ProtocolError, match="non-JSON"):
            client.chat_nonstream([{"role": "user", "content": "Hi"}])


# ---------------------------------------------------------------------------
# Error mapping tests
# ---------------------------------------------------------------------------


class TestErrorMapping:
    @pytest.mark.parametrize(
        "status_code,expected_exc",
        [
            (401, AuthenticationError),
            (403, AuthenticationError),
            (404, APIRequestError),
            (429, RateLimitError),
            (500, ServerError),
            (502, ServerError),
            (503, ServerError),
            (400, APIRequestError),
        ],
    )
    def test_http_error_status_codes(self, status_code, expected_exc):
        def handler(request):
            return httpx.Response(
                status_code=status_code,
                json={"error": {"message": "test error"}},
            )

        client = LLMClient(make_settings(), transport=_mock_transport(handler))
        with pytest.raises(expected_exc):
            client.chat([{"role": "user", "content": "Hi"}])

    def test_network_error(self):
        def handler(request):
            raise httpx.ConnectError("Connection refused")

        client = LLMClient(make_settings(), transport=_mock_transport(handler))
        with pytest.raises(NetworkError):
            client.chat([{"role": "user", "content": "Hi"}])

    def test_timeout_error(self):
        def handler(request):
            raise httpx.TimeoutException("timeout")

        client = LLMClient(make_settings(), transport=_mock_transport(handler))
        with pytest.raises(TimeoutError):
            client.chat([{"role": "user", "content": "Hi"}])

    def test_streaming_error_body_is_read_before_mapping(self):
        def handler(request):
            return httpx.Response(
                status_code=429,
                stream=httpx.ByteStream(b'{"error":{"message":"rate limited"}}'),
            )

        client = LLMClient(make_settings(), transport=_mock_transport(handler))
        with pytest.raises(RateLimitError, match="rate limited"):
            client.chat([{"role": "user", "content": "Hi"}])


# ---------------------------------------------------------------------------
# Retry logic tests
# ---------------------------------------------------------------------------


class TestRetryLogic:
    def test_retryable_error_types(self):
        """Verify which errors are retryable."""
        assert _is_retryable(NetworkError)
        assert _is_retryable(TimeoutError)
        assert _is_retryable(RateLimitError)
        assert _is_retryable(ServerError)

    def test_non_retryable_error_types(self):
        """Verify which errors are NOT retryable."""
        assert not _is_retryable(AuthenticationError)
        assert not _is_retryable(APIRequestError)
        assert not _is_retryable(ProtocolError)

    def test_backoff_delay_values(self):
        """Exponential backoff: 0.5, 1.0, 2.0, 4.0, 8.0, 10.0 (capped)."""
        delays = [_backoff_delay(i) for i in range(10)]
        assert delays[0] == 0.5
        assert delays[1] == 1.0
        assert delays[2] == 2.0
        assert delays[3] == 4.0
        assert delays[4] == 8.0
        # Capped at 10
        for d in delays[5:]:
            assert d == 10.0

    def test_retry_on_429(self):
        """429 should trigger retry."""
        call_count = [0]

        def handler(request):
            call_count[0] += 1
            if call_count[0] <= 2:
                return httpx.Response(
                    status_code=429,
                    json={"error": {"message": "rate limited"}},
                )
            return _stream_response([_sse_chunk("finally!"), None])

        client = LLMClient(make_settings(max_retries=3), transport=_mock_transport(handler))
        text, complete = client.chat([{"role": "user", "content": "Hi"}])
        assert text == "finally!"
        assert call_count[0] == 3  # 2 failures + 1 success

    def test_retry_exhausted(self):
        """When all retries fail, the last error should be raised."""
        call_count = [0]

        def handler(request):
            call_count[0] += 1
            return httpx.Response(
                status_code=500,
                json={"error": {"message": "boom"}},
            )

        client = LLMClient(make_settings(max_retries=2), transport=_mock_transport(handler))
        with pytest.raises(ServerError):
            client.chat([{"role": "user", "content": "Hi"}])
        # Initial + 2 retries = 3 attempts
        assert call_count[0] == 3

    def test_no_retry_on_401(self):
        """401 should NOT be retried."""
        call_count = [0]

        def handler(request):
            call_count[0] += 1
            return httpx.Response(status_code=401, json={"error": {}})

        client = LLMClient(make_settings(max_retries=3), transport=_mock_transport(handler))
        with pytest.raises(AuthenticationError):
            client.chat([{"role": "user", "content": "Hi"}])
        assert call_count[0] == 1  # Only one attempt

    def test_no_retry_on_404(self):
        """404 should NOT be retried."""
        call_count = [0]

        def handler(request):
            call_count[0] += 1
            return httpx.Response(status_code=404, json={"error": {}})

        client = LLMClient(make_settings(max_retries=3), transport=_mock_transport(handler))
        with pytest.raises(APIRequestError):
            client.chat([{"role": "user", "content": "Hi"}])
        assert call_count[0] == 1


# ---------------------------------------------------------------------------
# API key safety tests
# ---------------------------------------------------------------------------


class TestApiKeySafety:
    def test_api_key_not_in_assertion_messages(self):
        """API key should not appear in error messages."""
        key = "sk-very-secret-key-12345"

        def handler(request):
            return httpx.Response(status_code=401, json={"error": {}})

        client = LLMClient(make_settings(api_key=key), transport=_mock_transport(handler))
        try:
            client.chat([{"role": "user", "content": "Hi"}])
        except AuthenticationError as exc:
            assert key not in str(exc)
            assert "LLM_API_KEY" in str(exc)

    def test_provider_error_detail_redacts_echoed_api_key(self):
        """Provider error text might echo secrets; client-facing error must redact them."""
        key = "sk-very-secret-key-12345"

        def handler(request):
            return httpx.Response(
                status_code=429,
                json={"error": {"message": f"Authorization failed for Bearer {key}"}},
            )

        client = LLMClient(make_settings(api_key=key), transport=_mock_transport(handler))
        with pytest.raises(RateLimitError) as exc_info:
            client.chat([{"role": "user", "content": "Hi"}])
        message = str(exc_info.value)
        assert key not in message
        assert "Bearer [REDACTED]" in message

    def test_authorization_header_present_in_request(self):
        """Verify the Authorization header IS sent (but shouldn't be logged)."""
        captured_headers = {}

        def handler(request):
            captured_headers.update(dict(request.headers))
            return _stream_response([_sse_chunk("ok"), None])

        client = LLMClient(make_settings(api_key="sk-test-123"), transport=_mock_transport(handler))
        client.chat([{"role": "user", "content": "Hi"}])
        assert "authorization" in captured_headers
        assert captured_headers["authorization"] == "Bearer sk-test-123"


# ---------------------------------------------------------------------------
# Request structure tests
# ---------------------------------------------------------------------------


class TestRequestStructure:
    def test_request_includes_model(self):
        captured_body = {}

        def handler(request):
            captured_body.update(json.loads(request.content))
            return _stream_response([_sse_chunk("ok"), None])

        client = LLMClient(make_settings(model="my-model"), transport=_mock_transport(handler))
        client.chat([{"role": "user", "content": "Hi"}])
        assert captured_body["model"] == "my-model"

    def test_request_includes_messages(self):
        captured_body = {}

        def handler(request):
            captured_body.update(json.loads(request.content))
            return _stream_response([_sse_chunk("ok"), None])

        client = LLMClient(make_settings(), transport=_mock_transport(handler))
        messages = [
            {"role": "system", "content": "You are helpful."},
            {"role": "user", "content": "Hello"},
        ]
        client.chat(messages)
        assert captured_body["messages"] == [
            {"role": "system", "content": "You are helpful."},
            {"role": "user", "content": "Hello"},
        ]

    def test_request_includes_temperature(self):
        captured_body = {}

        def handler(request):
            captured_body.update(json.loads(request.content))
            return _stream_response([_sse_chunk("ok"), None])

        client = LLMClient(make_settings(temperature=0.3), transport=_mock_transport(handler))
        client.chat([{"role": "user", "content": "Hi"}])
        assert captured_body["temperature"] == 0.3

    def test_request_stream_is_true(self):
        captured_body = {}

        def handler(request):
            captured_body.update(json.loads(request.content))
            return _stream_response([_sse_chunk("ok"), None])

        client = LLMClient(make_settings(), transport=_mock_transport(handler))
        client.chat([{"role": "user", "content": "Hi"}])
        assert captured_body["stream"] is True

    def test_retry_rebuilds_payload_without_duplicate_environment(self):
        from llm_cli.prompt import EnvironmentContext

        captured_bodies = []

        def handler(request):
            captured_bodies.append(json.loads(request.content))
            if len(captured_bodies) == 1:
                return httpx.Response(status_code=500, json={"error": {"message": "retry"}})
            return _stream_response([_sse_chunk("ok"), None])

        client = LLMClient(make_settings(max_retries=1), transport=_mock_transport(handler))
        client.chat(
            [{"role": "system", "content": "S"}, {"role": "user", "content": "Hi"}],
            environment_context=EnvironmentContext("/repo", "linux", "bash"),
        )
        assert len(captured_bodies) == 2
        for body in captured_bodies:
            environments = [
                message
                for message in body["messages"]
                if str(message.get("content", "")).startswith("<environment>")
            ]
            assert len(environments) == 1
            assert body["messages"][0] == {"role": "system", "content": "S"}
            assert body["messages"][1]["content"].startswith("<environment>")
