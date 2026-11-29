"""Conversation state management.

Maintains the message history for a single session, with support for:
- System prompt management
- User/assistant message tracking
- Context truncation (pair-aware)
- Rollback on failure
- Retry support
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Role = Literal["system", "user", "assistant"]
ContentBlock = dict[str, Any]
MessageContent = str | list[ContentBlock]


@dataclass(frozen=True)
class Message:
    """A single chat message."""

    role: Role
    content: MessageContent

    def __post_init__(self) -> None:
        if self.role not in ("system", "user", "assistant"):
            raise ValueError(f"Unsupported message role: {self.role!r}")
        if isinstance(self.content, str):
            return
        if not isinstance(self.content, list) or not all(isinstance(b, dict) for b in self.content):
            raise TypeError("Message content must be a string or a list of content blocks.")


@dataclass
class Conversation:
    """Manages message history for a single chat session."""

    system_prompt: str
    _messages: list[Message] = field(default_factory=list)
    _max_context: int = 40
    _last_user_input: str | None = field(default=None)
    _truncated: bool = field(default=False)

    compaction_threshold_tokens: int = 0
    compaction_count: int = field(default=0, init=False)
    retry_pending: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        # Initialize with system message
        self._messages = [Message(role="system", content=self.system_prompt)]

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def messages(self) -> list[Message]:
        """Return a copy of current messages (excluding system as first)."""
        return list(self._messages)

    @property
    def user_assistant_messages(self) -> list[Message]:
        """Return user and assistant messages only (no system)."""
        return [m for m in self._messages if m.role in ("user", "assistant")]

    @property
    def message_count(self) -> int:
        """Total number of messages in history (including system)."""
        return len(self._messages)

    @property
    def user_assistant_count(self) -> int:
        """Number of non-system messages."""
        return len(self.user_assistant_messages)

    @property
    def last_user_input(self) -> str | None:
        """The most recent user input (for retry)."""
        return self._last_user_input

    @property
    def was_truncated(self) -> bool:
        """Whether context has been truncated in this session."""
        return self._truncated

    # ------------------------------------------------------------------
    # Message management
    # ------------------------------------------------------------------

    def add_user_message(self, content: str) -> None:
        """Add a user message to history. Empty content is ignored."""
        stripped = content.strip()
        if not stripped:
            return
        self.retry_pending = False
        self._last_user_input = stripped
        self._messages.append(Message(role="user", content=stripped))
        self._trim_if_needed()

    def add_assistant_message(self, content: str) -> None:
        """Add a complete assistant response to history."""
        if not content.strip():
            return
        self._messages.append(Message(role="assistant", content=content))
        self._trim_if_needed()

    def add_assistant_tool_call(
        self,
        *,
        call_id: str,
        name: str,
        arguments: dict[str, Any],
        text: str = "",
    ) -> None:
        """Add an assistant message containing a tool call."""
        blocks: list[ContentBlock] = []
        if text:
            blocks.append({"type": "text", "text": text})
        blocks.append(
            {
                "type": "tool_use",
                "id": call_id,
                "name": name,
                "arguments": arguments,
            }
        )
        self._messages.append(Message(role="assistant", content=blocks))
        self._trim_if_needed()

    def add_assistant_tool_calls(
        self,
        *,
        calls: list[dict[str, Any]],
        text: str = "",
    ) -> None:
        """Add one assistant message containing one or more tool calls."""
        if not calls and not text.strip():
            return
        blocks: list[ContentBlock] = []
        if text:
            blocks.append({"type": "text", "text": text})
        for call in calls:
            blocks.append(
                {
                    "type": "tool_use",
                    "id": call["call_id"],
                    "name": call["name"],
                    "arguments": call["arguments"],
                }
            )
        if blocks:
            self._messages.append(Message(role="assistant", content=blocks))
            self._trim_if_needed()

    def add_tool_result_message(
        self,
        *,
        tool_call_id: str,
        content: str,
        is_error: bool,
    ) -> None:
        """Add a user-side tool_result content block."""
        self._messages.append(
            Message(
                role="user",
                content=[
                    {
                        "type": "tool_result",
                        "tool_call_id": tool_call_id,
                        "content": content,
                        "is_error": is_error,
                    }
                ],
            )
        )
        self._trim_if_needed()

    def add_tool_result_messages(self, messages: list[dict[str, Any]]) -> None:
        """Add one user-side message containing multiple tool_result blocks."""
        if not messages:
            return
        self._messages.append(
            Message(
                role="user",
                content=[
                    {
                        "type": "tool_result",
                        "tool_call_id": message["tool_call_id"],
                        "content": message["content"],
                        "is_error": message["is_error"],
                    }
                    for message in messages
                ],
            )
        )
        self._trim_if_needed()

    def set_system_prompt(self, prompt: str) -> None:
        """Replace system prompt and clear all user/assistant history."""
        self.system_prompt = prompt
        self.clear()

    def clear(self) -> None:
        """Clear all user and assistant messages, keeping the system message."""
        self._messages = [Message(role="system", content=self.system_prompt)]
        self._last_user_input = None
        self._truncated = False
        self.compaction_count = 0
        self.retry_pending = False

    def rollback_last_user(self) -> str | None:
        """Remove the most recent user message (e.g., after a failed request).

        Returns the removed message content, or None if nothing to roll back.
        """
        # Find the last user message
        for i in range(len(self._messages) - 1, -1, -1):
            if self._messages[i].role == "user":
                removed = self._messages.pop(i)
                return removed.content
        return None

    # ------------------------------------------------------------------
    # API serialization
    # ------------------------------------------------------------------

    def as_api_messages(self) -> list[dict[str, Any]]:
        """Return messages as a list of dicts for the API request."""
        return serialize_messages(self._messages)

    def apply_summary(self, summary: Message, retained: list[Message]) -> None:
        """Commit a validated summary and the verbatim remainder together."""
        self._messages = [self._messages[0], summary, *retained]
        self.compaction_count += 1

    # ------------------------------------------------------------------
    # Context trimming
    # ------------------------------------------------------------------

    def _trim_if_needed(self) -> None:
        """Trim oldest user/assistant pairs if over max context."""
        if self.compaction_threshold_tokens:
            return
        max_non_system = self._max_context
        while self.user_assistant_count > max_non_system:
            self._trim_one_pair()

    def _trim_one_pair(self) -> None:
        """Remove the oldest complete user/assistant pair.

        If the oldest non-system message is not from user (unusual edge case),
        trim the single oldest message instead.
        """
        non_system = [(i, m) for i, m in enumerate(self._messages) if m.role != "system"]
        if not non_system:
            return

        # Find the oldest user message and its following assistant
        for idx, (__, m) in enumerate(non_system):
            if m.role == "user":
                # Check if there's a following assistant message
                user_pos = non_system[idx][0]
                assistant_pos = None
                if idx + 1 < len(non_system) and non_system[idx + 1][1].role == "assistant":
                    assistant_pos = non_system[idx + 1][0]
                    # Remove both
                    del self._messages[assistant_pos]
                    del self._messages[user_pos]
                else:
                    # No following assistant, just remove the user message
                    del self._messages[user_pos]
                self._truncated = True
                return

        # Fallback: remove the oldest non-system message
        if non_system:
            del self._messages[non_system[0][0]]
            self._truncated = True


def serialize_messages(messages: list[Message]) -> list[dict[str, Any]]:
    return [item for message in messages for item in _message_to_api_messages(message)]


def _message_to_api_messages(message: Message) -> list[dict[str, Any]]:
    if isinstance(message.content, str):
        return [{"role": message.role, "content": message.content}]

    if message.role == "assistant":
        text_parts: list[str] = []
        tool_calls: list[dict[str, Any]] = []
        for block in message.content:
            if block.get("type") == "text":
                text_parts.append(str(block.get("text", "")))
            if block.get("type") == "tool_use":
                tool_calls.append(
                    {
                        "id": block["id"],
                        "type": "function",
                        "function": {
                            "name": block["name"],
                            "arguments": _json_arguments(block.get("arguments", {})),
                        },
                    }
                )
        api_message: dict[str, Any] = {
            "role": "assistant",
            "content": "".join(text_parts) or None,
        }
        if tool_calls:
            api_message["tool_calls"] = tool_calls
        return [api_message]

    tool_results: list[dict[str, Any]] = []
    text_parts = []
    for block in message.content:
        if block.get("type") == "tool_result":
            tool_results.append(
                {
                    "role": "tool",
                    "tool_call_id": block["tool_call_id"],
                    "content": block["content"],
                }
            )
        elif block.get("type") == "text":
            text_parts.append(str(block.get("text", "")))
    if tool_results:
        return tool_results
    return [{"role": message.role, "content": "".join(text_parts)}]


def _json_arguments(arguments: Any) -> str:
    import json

    return json.dumps(arguments, ensure_ascii=False)
