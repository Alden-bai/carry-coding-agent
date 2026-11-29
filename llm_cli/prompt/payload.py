"""Unified API payload assembly."""

from __future__ import annotations

from collections.abc import Sequence
from copy import deepcopy
from typing import Any

from llm_cli.prompt.cache import PromptCachePolicy
from llm_cli.prompt.environment import EnvironmentContext
from llm_cli.prompt.reminders import SystemReminder, render_reminder_messages


def assemble_api_payload(
    *,
    model: str,
    system_prompt: str,
    conversation_messages: Sequence[dict[str, Any]],
    tool_definitions: Sequence[dict[str, Any]],
    environment_context: EnvironmentContext | None,
    conversation_reminders: Sequence[SystemReminder] = (),
    turn_reminders: Sequence[SystemReminder] = (),
    cache_policy: PromptCachePolicy | None = None,
    stream: bool = True,
    temperature: float | None = None,
) -> dict[str, Any]:
    """Build the single request payload used by all model calls.

    The stable system and tools channels are separated from transient messages so
    environment changes and Plan Mode reminders do not invalidate cached blocks.
    """
    cache_policy = cache_policy or PromptCachePolicy()
    payload: dict[str, Any] = {
        "model": model,
        "stream": stream,
        "system": _system_channel(system_prompt, cache_policy),
        "messages": _message_channel(
            conversation_messages=conversation_messages,
            environment_context=environment_context,
            conversation_reminders=conversation_reminders,
            turn_reminders=turn_reminders,
        ),
    }
    if temperature is not None:
        payload["temperature"] = temperature

    tools = _tools_channel(tool_definitions, cache_policy)
    if tools:
        payload["tools"] = tools
    return payload


def _system_channel(system_prompt: str, cache_policy: PromptCachePolicy) -> list[dict[str, Any]]:
    block: dict[str, Any] = {"type": "text", "text": system_prompt}
    if cache_policy.system:
        block["cache_control"] = cache_policy.block()
    return [block]


def _message_channel(
    *,
    conversation_messages: Sequence[dict[str, Any]],
    environment_context: EnvironmentContext | None,
    conversation_reminders: Sequence[SystemReminder],
    turn_reminders: Sequence[SystemReminder],
) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    if environment_context is not None:
        messages.append(environment_context.to_message())
    messages.extend(render_reminder_messages(conversation_reminders, scope="conversation"))
    messages.extend(_history_messages(conversation_messages))
    messages.extend(render_reminder_messages(turn_reminders, scope="turn"))
    return messages


def _history_messages(messages: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    return [deepcopy(message) for message in messages if message.get("role") != "system"]


def _tools_channel(
    tool_definitions: Sequence[dict[str, Any]],
    cache_policy: PromptCachePolicy,
) -> list[dict[str, Any]]:
    tools = [deepcopy(definition) for definition in tool_definitions]
    if tools and cache_policy.tools:
        tools[-1]["cache_control"] = cache_policy.block()
    return tools
