"""LLM API client with streaming, error mapping, and retry.

Encapsulates all HTTP communication with an OpenAI-compatible
Chat Completions endpoint. Supports:
- Streaming (SSE) and non-streaming modes
- Mock transport injection for testing
- Exponential backoff retry for recoverable errors
- Error classification into project exception types
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator

import httpx

from llm_cli.config import Settings
from llm_cli.errors import (
    APIRequestError,
    AuthenticationError,
    NetworkError,
    ProtocolError,
    RateLimitError,
    ServerError,
    StreamInterruptedError,
    TimeoutError,
)
from llm_cli.model_stream import (
    ModelResponseCompleted,
    ModelResponseStarted,
    ModelStreamEvent,
    ModelTextDelta,
    ModelToolCallDelta,
)
from llm_cli.prompt import (
    EnvironmentContext,
    PromptCachePolicy,
    SystemReminder,
    assemble_api_payload,
)
from llm_cli.tool_events import ToolCallStreamParser, ToolUseComplete, ToolUseParseError
from llm_cli.tool_messages import to_openai_tools
from llm_cli.usage import parse_usage

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Status callback
# ---------------------------------------------------------------------------

StatusCallback = Callable[[str], None]
ChunkCallback = Callable[[str], None]


@dataclass(frozen=True, slots=True)
class ChatCompletionResult:
    """Structured result for a streaming chat completion."""

    text: str
    is_complete: bool
    tool_calls: list[ToolUseComplete]
    tool_errors: list[ToolUseParseError]
    metadata: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------


class LLMClient:
    """HTTP client for OpenAI-compatible Chat Completions API."""

    def __init__(
        self,
        settings: Settings,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._transport = transport

    def _build_client(self) -> httpx.Client:
        """Create an httpx Client with appropriate configuration."""
        return httpx.Client(
            transport=self._transport,
            base_url=self._settings.safe_base_url,
            timeout=self._settings.timeout_seconds,
            headers={
                "Authorization": f"Bearer {self._settings.api_key}",
                "Content-Type": "application/json",
            },
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def chat(
        self,
        messages: list[dict[str, Any]],
        on_status: StatusCallback | None = None,
        on_chunk: ChunkCallback | None = None,
        tool_definitions: list[dict[str, Any]] | None = None,
        system_prompt: str | None = None,
        environment_context: EnvironmentContext | None = None,
        conversation_reminders: list[SystemReminder] | None = None,
        turn_reminders: list[SystemReminder] | None = None,
    ) -> tuple[str, bool]:
        """Send a chat completion request (streaming) and return the response.

        Args:
            messages: List of {"role": ..., "content": ...} dicts.
            on_status: Optional callback for status updates (retries, etc.).

        Returns:
            Tuple of (full_response_text, is_complete).
            is_complete is False if the stream was interrupted.
        """
        last_error: Exception | None = None

        for attempt in range(self._settings.max_retries + 1):
            try:
                if attempt > 0 and on_status:
                    on_status(f"Retrying ({attempt}/{self._settings.max_retries})...")
                result = self._do_chat_request(
                    messages,
                    on_status,
                    on_chunk,
                    tool_definitions=tool_definitions,
                    system_prompt=system_prompt,
                    environment_context=environment_context,
                    conversation_reminders=conversation_reminders,
                    turn_reminders=turn_reminders,
                )
                return result.text, result.is_complete
            except (NetworkError, TimeoutError, RateLimitError, ServerError) as exc:
                last_error = exc
                if attempt >= self._settings.max_retries:
                    break
                if not _is_retryable(type(exc)):
                    raise
                delay = _backoff_delay(attempt)
                if on_status:
                    on_status(
                        f"Request failed: {exc}. "
                        f"Retrying in {delay:.1f}s ({attempt + 1}/{self._settings.max_retries})..."
                    )
                time.sleep(delay)
            except (AuthenticationError, APIRequestError, ProtocolError):
                # Non-retryable errors — re-raise immediately
                raise

        # All retries exhausted
        assert last_error is not None
        raise last_error

    def chat_structured(
        self,
        messages: list[dict[str, Any]],
        on_status: StatusCallback | None = None,
        on_chunk: ChunkCallback | None = None,
        tool_definitions: list[dict[str, Any]] | None = None,
        system_prompt: str | None = None,
        environment_context: EnvironmentContext | None = None,
        conversation_reminders: list[SystemReminder] | None = None,
        turn_reminders: list[SystemReminder] | None = None,
    ) -> ChatCompletionResult:
        """Send a streaming request and return text plus parsed tool calls."""
        last_error: Exception | None = None

        for attempt in range(self._settings.max_retries + 1):
            try:
                if attempt > 0 and on_status:
                    on_status(f"Retrying ({attempt}/{self._settings.max_retries})...")
                return self._do_chat_request(
                    messages,
                    on_status,
                    on_chunk,
                    tool_definitions=tool_definitions,
                    system_prompt=system_prompt,
                    environment_context=environment_context,
                    conversation_reminders=conversation_reminders,
                    turn_reminders=turn_reminders,
                )
            except (NetworkError, TimeoutError, RateLimitError, ServerError) as exc:
                last_error = exc
                if attempt >= self._settings.max_retries:
                    break
                if not _is_retryable(type(exc)):
                    raise
                delay = _backoff_delay(attempt)
                if on_status:
                    on_status(
                        f"Request failed: {exc}. "
                        f"Retrying in {delay:.1f}s ({attempt + 1}/{self._settings.max_retries})..."
                    )
                time.sleep(delay)
            except (AuthenticationError, APIRequestError, ProtocolError):
                raise

        assert last_error is not None
        raise last_error

    def stream_chat_events(
        self,
        messages: list[dict[str, Any]],
        tool_definitions: list[dict[str, Any]] | None = None,
        system_prompt: str | None = None,
        environment_context: EnvironmentContext | None = None,
        conversation_reminders: list[SystemReminder] | None = None,
        turn_reminders: list[SystemReminder] | None = None,
    ) -> Iterator[ModelStreamEvent]:
        """Stream protocol-level response events for the Agent loop."""
        yield from self._do_chat_stream_request(
            messages,
            tool_definitions=tool_definitions,
            system_prompt=system_prompt,
            environment_context=environment_context,
            conversation_reminders=conversation_reminders,
            turn_reminders=turn_reminders,
        )

    def _do_chat_request(
        self,
        messages: list[dict[str, Any]],
        on_status: StatusCallback | None = None,
        on_chunk: ChunkCallback | None = None,
        tool_definitions: list[dict[str, Any]] | None = None,
        system_prompt: str | None = None,
        environment_context: EnvironmentContext | None = None,
        conversation_reminders: list[SystemReminder] | None = None,
        turn_reminders: list[SystemReminder] | None = None,
    ) -> ChatCompletionResult:
        """Execute a single chat request (streaming)."""
        payload = self._build_payload(
            messages,
            tool_definitions=tool_definitions,
            system_prompt=system_prompt,
            environment_context=environment_context,
            conversation_reminders=conversation_reminders,
            turn_reminders=turn_reminders,
            stream=True,
        )

        try:
            with self._build_client() as client:
                with client.stream(
                    "POST",
                    "/chat/completions",
                    json=payload,
                ) as response:
                    _check_response_status(response, api_key=self._settings.api_key)

                    # Parse SSE stream
                    return _parse_sse_stream_result(response, on_chunk=on_chunk)

        except httpx.TimeoutException:
            raise TimeoutError(
                f"Request timed out after {self._settings.timeout_seconds}s. "
                "Check your network or increase LLM_TIMEOUT_SECONDS."
            )
        except httpx.ConnectError as exc:
            raise NetworkError(
                f"Connection failed: {exc}. "
                f"Check LLM_BASE_URL ({self._settings.safe_base_url}) "
                "and your network."
            )
        except httpx.NetworkError as exc:
            raise NetworkError(f"Network error: {exc}.")

    def _do_chat_stream_request(
        self,
        messages: list[dict[str, Any]],
        tool_definitions: list[dict[str, Any]] | None = None,
        system_prompt: str | None = None,
        environment_context: EnvironmentContext | None = None,
        conversation_reminders: list[SystemReminder] | None = None,
        turn_reminders: list[SystemReminder] | None = None,
    ) -> Iterator[ModelStreamEvent]:
        payload = self._build_payload(
            messages,
            tool_definitions=tool_definitions,
            system_prompt=system_prompt,
            environment_context=environment_context,
            conversation_reminders=conversation_reminders,
            turn_reminders=turn_reminders,
            stream=True,
        )

        try:
            with self._build_client() as client:
                with client.stream("POST", "/chat/completions", json=payload) as response:
                    _check_response_status(response, api_key=self._settings.api_key)
                    yield from _iter_sse_model_events(response)
        except httpx.TimeoutException:
            raise TimeoutError(
                f"Request timed out after {self._settings.timeout_seconds}s. "
                "Check your network or increase LLM_TIMEOUT_SECONDS."
            )
        except httpx.ConnectError as exc:
            raise NetworkError(
                f"Connection failed: {exc}. "
                f"Check LLM_BASE_URL ({self._settings.safe_base_url}) "
                "and your network."
            )
        except httpx.NetworkError as exc:
            raise NetworkError(f"Network error: {exc}.")

    def chat_nonstream(
        self,
        messages: list[dict[str, Any]],
        on_status: StatusCallback | None = None,
        system_prompt: str | None = None,
        environment_context: EnvironmentContext | None = None,
        conversation_reminders: list[SystemReminder] | None = None,
        turn_reminders: list[SystemReminder] | None = None,
    ) -> str:
        """Send a non-streaming chat completion request.

        Returns the assistant's response text.
        """
        last_error: Exception | None = None

        for attempt in range(self._settings.max_retries + 1):
            try:
                return self._do_nonstream_request(
                    messages,
                    system_prompt=system_prompt,
                    environment_context=environment_context,
                    conversation_reminders=conversation_reminders,
                    turn_reminders=turn_reminders,
                )
            except (NetworkError, TimeoutError, RateLimitError, ServerError) as exc:
                last_error = exc
                if attempt >= self._settings.max_retries:
                    break
                if not _is_retryable(type(exc)):
                    raise
                delay = _backoff_delay(attempt)
                if on_status:
                    on_status(f"Retrying ({attempt + 1}/{self._settings.max_retries})...")
                time.sleep(delay)
            except (AuthenticationError, APIRequestError, ProtocolError):
                raise

        assert last_error is not None
        raise last_error

    def _do_nonstream_request(
        self,
        messages: list[dict[str, Any]],
        *,
        system_prompt: str | None = None,
        environment_context: EnvironmentContext | None = None,
        conversation_reminders: list[SystemReminder] | None = None,
        turn_reminders: list[SystemReminder] | None = None,
    ) -> str:
        """Execute a single non-streaming chat request."""
        payload = self._build_payload(
            messages,
            tool_definitions=None,
            system_prompt=system_prompt,
            environment_context=environment_context,
            conversation_reminders=conversation_reminders,
            turn_reminders=turn_reminders,
            stream=False,
        )

        try:
            with self._build_client() as client:
                response = client.post("/chat/completions", json=payload)
                _check_response_status(response, api_key=self._settings.api_key)
                try:
                    data = response.json()
                except json.JSONDecodeError as exc:
                    raise ProtocolError("API returned non-JSON response.") from exc

                try:
                    choices = data["choices"]
                    if not choices:
                        raise ProtocolError("API returned empty choices array.")
                    message = choices[0].get("message")
                    if not message:
                        raise ProtocolError("API response missing 'message' field.")
                    content = message.get("content", "")
                    return content
                except (KeyError, IndexError, TypeError) as exc:
                    keys = list(data.keys()) if isinstance(data, dict) else type(data).__name__
                    raise ProtocolError(
                        f"Unexpected API response structure: {exc}. Response keys: {keys}"
                    )

        except httpx.TimeoutException:
            raise TimeoutError(f"Request timed out after {self._settings.timeout_seconds}s.")
        except httpx.ConnectError as exc:
            raise NetworkError(f"Connection failed: {exc}.")
        except httpx.NetworkError as exc:
            raise NetworkError(f"Network error: {exc}.")

    def _build_payload(
        self,
        messages: list[dict[str, Any]],
        *,
        tool_definitions: list[dict[str, Any]] | None,
        system_prompt: str | None,
        environment_context: EnvironmentContext | None,
        conversation_reminders: list[SystemReminder] | None,
        turn_reminders: list[SystemReminder] | None,
        stream: bool,
    ) -> dict[str, Any]:
        resolved_system_prompt = system_prompt
        if resolved_system_prompt is None:
            resolved_system_prompt = _extract_system_prompt(messages)

        assembled = assemble_api_payload(
            model=self._settings.model,
            system_prompt=resolved_system_prompt,
            conversation_messages=messages,
            tool_definitions=tool_definitions or [],
            environment_context=environment_context,
            conversation_reminders=conversation_reminders or [],
            turn_reminders=turn_reminders or [],
            cache_policy=PromptCachePolicy(system=False, tools=False),
            stream=stream,
            temperature=self._settings.temperature,
        )
        payload: dict[str, Any] = {
            "model": self._settings.model,
            "messages": [
                {"role": "system", "content": resolved_system_prompt},
                *assembled["messages"],
            ],
            "stream": stream,
        }
        if self._settings.temperature is not None:
            payload["temperature"] = self._settings.temperature
        tools = to_openai_tools(list(tool_definitions or []))
        if tools:
            payload["tools"] = tools
        return payload


# ---------------------------------------------------------------------------
# Response status checking
# ---------------------------------------------------------------------------


def _check_response_status(response: httpx.Response, api_key: str = "") -> None:
    """Map HTTP status codes to project exception types."""
    status = response.status_code

    if 200 <= status < 300:
        return

    # Try to extract server error detail
    detail = _extract_error_detail(response, api_key=api_key)

    if status == 401:
        raise AuthenticationError("Authentication failed (401). Check your LLM_API_KEY.")
    if status == 403:
        raise AuthenticationError(
            "Access denied (403). Your API key may not have permission for this resource."
        )
    if status == 404:
        raise APIRequestError(
            "Resource not found (404). Check LLM_BASE_URL, the API path, "
            f"or the model name '{_model_from_response(response)}'."
        )
    if status == 429:
        raise RateLimitError(f"Rate limited (429). {detail or 'Please wait and try again.'}")
    if status >= 500:
        raise ServerError(
            f"Server error ({status}). {detail or 'The API service is temporarily unavailable.'}"
        )
    if 400 <= status < 500:
        raise APIRequestError(
            f"API request error ({status}). {detail or 'Check your request parameters.'}"
        )


def _extract_error_detail(response: httpx.Response, api_key: str = "") -> str:
    """Safely extract an error message from the response body."""
    data = _safe_response_json(response)
    if not isinstance(data, dict):
        return ""

    error = data.get("error", {})
    if isinstance(error, dict):
        return _redact_sensitive(error.get("message", ""), api_key=api_key)
    if isinstance(error, str):
        return _redact_sensitive(error, api_key=api_key)
    return ""


def _safe_response_json(response: httpx.Response) -> object | None:
    """Read JSON from normal or streaming responses without leaking transport errors."""
    try:
        return response.json()
    except httpx.ResponseNotRead:
        try:
            response.read()
            return response.json()
        except (httpx.HTTPError, json.JSONDecodeError):
            return None
    except (json.JSONDecodeError, AttributeError):
        return None


def _redact_sensitive(text: str, api_key: str = "") -> str:
    """Redact API keys and Authorization-like values from provider error text."""
    if not text:
        return ""
    redacted = text
    if api_key:
        redacted = redacted.replace(api_key, "[REDACTED]")
    redacted = re.sub(r"Bearer\s+[A-Za-z0-9._~+/=-]+", "Bearer [REDACTED]", redacted)
    redacted = re.sub(r"sk-[A-Za-z0-9._-]+", "sk-[REDACTED]", redacted)
    return redacted


def _model_from_response(response: httpx.Response) -> str:
    """Try to extract model from the request that was made."""
    # We can't easily get the request body from httpx response,
    # so return a generic message.
    return "configured model"


# ---------------------------------------------------------------------------
# SSE stream parsing
# ---------------------------------------------------------------------------


def _parse_sse_stream(
    response: httpx.Response,
    on_chunk: ChunkCallback | None = None,
) -> tuple[str, bool]:
    """Parse an SSE (Server-Sent Events) stream from a chat completion response.

    Returns:
        Tuple of (full_text, is_complete).
        is_complete is False if the stream ended without [DONE].
    """
    result = _parse_sse_stream_result(response, on_chunk=on_chunk)
    return result.text, result.is_complete


def _parse_sse_stream_result(
    response: httpx.Response,
    on_chunk: ChunkCallback | None = None,
) -> ChatCompletionResult:
    """Parse text and tool calls from an SSE chat completion response."""
    chunks: list[str] = []
    seen_done = False
    tool_parser = ToolCallStreamParser()
    metadata: dict[str, Any] = {}

    try:
        for line in response.iter_lines():
            line = line.strip()
            if not line:
                continue
            if line.startswith(":"):
                # SSE comment line — skip
                continue
            if line == "data: [DONE]":
                seen_done = True
                break
            if not line.startswith("data: "):
                continue

            # Remove "data: " prefix
            json_str = line[6:]

            try:
                data = json.loads(json_str)
            except json.JSONDecodeError:
                logger.debug("Failed to parse SSE JSON line: %s", json_str[:200])
                continue
            if isinstance(data.get("usage"), dict):
                metadata["usage"] = parse_usage(data["usage"]).to_dict()

            try:
                choices = data.get("choices", [])
                if choices:
                    for choice in choices:
                        delta = choice.get("delta", {})
                        if not isinstance(delta, dict):
                            continue
                        content = delta.get("content", "")
                        if content:
                            chunks.append(content)
                            if on_chunk:
                                on_chunk(content)
                        tool_parser.process_delta(delta)
                        if choice.get("finish_reason") == "tool_calls":
                            tool_parser.complete_all()
            except (IndexError, KeyError, TypeError):
                continue

    except httpx.StreamError as exc:
        # Stream ended prematurely
        full_text = "".join(chunks)
        if not full_text:
            raise StreamInterruptedError("Stream ended before any content was received.") from exc
        tool_parser.finish()
        return ChatCompletionResult(
            text=full_text,
            is_complete=False,
            tool_calls=list(tool_parser.completed),
            tool_errors=list(tool_parser.errors),
            metadata=metadata,
        )

    full_text = "".join(chunks)
    tool_parser.finish()
    if not full_text and not tool_parser.completed and not tool_parser.errors:
        raise ProtocolError("Stream produced no content.")

    return ChatCompletionResult(
        text=full_text,
        is_complete=seen_done,
        tool_calls=list(tool_parser.completed),
        tool_errors=list(tool_parser.errors),
        metadata=metadata,
    )


def _iter_sse_model_events(response: httpx.Response) -> Iterator[ModelStreamEvent]:
    """Parse an SSE stream into protocol-level events without executing tools."""
    seen_done = False
    saw_payload = False
    stop_reason: str | None = None
    metadata: dict[str, Any] = {}
    yield ModelResponseStarted()

    try:
        for line in response.iter_lines():
            line = line.strip()
            if not line or line.startswith(":"):
                continue
            if line == "data: [DONE]":
                seen_done = True
                break
            if not line.startswith("data: "):
                continue

            json_str = line[6:]
            try:
                data = json.loads(json_str)
            except json.JSONDecodeError:
                logger.debug("Failed to parse SSE JSON line: %s", json_str[:200])
                continue
            if isinstance(data.get("usage"), dict):
                metadata["usage"] = parse_usage(data["usage"]).to_dict()

            choices = data.get("choices", [])
            if not isinstance(choices, list):
                continue
            for choice in choices:
                if not isinstance(choice, dict):
                    continue
                finish_reason = choice.get("finish_reason")
                if isinstance(finish_reason, str):
                    stop_reason = finish_reason
                delta = choice.get("delta", {})
                if not isinstance(delta, dict):
                    continue
                content = delta.get("content", "")
                if content:
                    saw_payload = True
                    yield ModelTextDelta(str(content))
                if delta.get("tool_calls"):
                    saw_payload = True
                    yield ModelToolCallDelta(delta)
    except httpx.StreamError as exc:
        if not saw_payload:
            raise StreamInterruptedError("Stream ended before any content was received.") from exc
        yield ModelResponseCompleted(
            is_complete=False,
            stop_reason=stop_reason,
            metadata=metadata,
        )
        return

    if not saw_payload:
        raise ProtocolError("Stream produced no content.")
    yield ModelResponseCompleted(
        is_complete=seen_done,
        stop_reason=stop_reason,
        metadata=metadata,
    )


def _extract_system_prompt(messages: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for message in messages:
        if message.get("role") != "system":
            continue
        content = message.get("content", "")
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    parts.append(str(block.get("text", "")))
    return "\n\n".join(part for part in parts if part.strip())


# ---------------------------------------------------------------------------
# Retry logic
# ---------------------------------------------------------------------------

_RETRYABLE: tuple[type[Exception], ...] = (
    NetworkError,
    TimeoutError,
    RateLimitError,
    ServerError,
)


def _is_retryable(exc_type: type[Exception]) -> bool:
    """Check if an exception type is eligible for automatic retry."""
    return issubclass(exc_type, _RETRYABLE)


def _backoff_delay(attempt: int) -> float:
    """Compute exponential backoff delay for a given attempt number (0-indexed).

    Delays: 0.5s, 1.0s, 2.0s, capped at 10s.
    """
    return min(0.5 * (2**attempt), 10.0)
