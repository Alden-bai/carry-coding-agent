"""ReAct-style Agent loop for model/tool interaction."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any

from llm_cli.agent_config import AgentConfig, AgentMode
from llm_cli.agent_events import (
    AgentCancelled,
    AgentCompleted,
    AgentEvent,
    AgentFailed,
    AgentStarted,
    AgentStopped,
    IterationCompleted,
    IterationFailed,
    IterationStarted,
    PermissionRequested,
    PermissionResolved,
    PlanGenerated,
    ResponseCompleted,
    ResponseStarted,
    TextDelta,
    ToolCallsDetected,
)
from llm_cli.compaction import CompactionError, SupportsStreamChat, prepare_messages
from llm_cli.conversation import Conversation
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
from llm_cli.model_stream import ModelResponseStarted
from llm_cli.permissions.checker import PermissionChecker
from llm_cli.permissions.models import (
    PermissionCheck,
    PermissionDecision,
    PermissionMode,
    PermissionResponse,
)
from llm_cli.prompt import (
    build_environment_context,
    build_plan_mode_reminders,
)
from llm_cli.stream_collector import CollectedResponse, StreamCollectionError, StreamCollector
from llm_cli.tool_batches import ToolBatchExecutor, ToolExecutionRecord, partition_tool_calls
from llm_cli.tool_events import ToolUseComplete
from llm_cli.tool_messages import build_permission_denied_result, build_tool_result_message
from llm_cli.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)

StreamCollectorFactory = Callable[[], StreamCollector]

_RETRYABLE_AGENT_ERRORS: tuple[type[Exception], ...] = (
    NetworkError,
    TimeoutError,
    RateLimitError,
    ServerError,
    StreamInterruptedError,
)
_NON_RETRYABLE_AGENT_ERRORS: tuple[type[Exception], ...] = (
    AuthenticationError,
    APIRequestError,
    ProtocolError,
)


class AgentFatalError(RuntimeError):
    """Fatal run-level state error."""


class Agent:
    """Coordinate model requests, streamed collection, tool batches, and session state."""

    def __init__(
        self,
        *,
        client: SupportsStreamChat,
        registry: ToolRegistry,
        config: AgentConfig,
        conversation: Conversation,
        stream_collector_factory: StreamCollectorFactory = StreamCollector,
        tool_executor: ToolBatchExecutor | None = None,
        permission_checker: PermissionChecker | None = None,
    ) -> None:
        self._client = client
        self._registry = registry
        self._config = config
        self._conversation = conversation
        self._stream_collector_factory = stream_collector_factory
        self._tool_executor = tool_executor or ToolBatchExecutor(
            registry,
            max_parallel_tools=config.max_parallel_tools,
        )
        self._permission_checker = permission_checker
        self._fallback_workspace_root = _infer_workspace_root(registry)
        self._mode: AgentMode = config.default_mode
        self._running = False
        self._seen_call_ids: set[str] = set()

    @property
    def mode(self) -> AgentMode:
        return self._mode

    def set_mode(self, mode: AgentMode) -> AgentEvent:
        try:
            normalized = PermissionMode(mode).value
        except ValueError as exc:
            raise ValueError(
                "mode must be one of default, accept_edits, plan, bypass_permissions"
            ) from exc
        self._mode = normalized
        from llm_cli.agent_events import ModeChanged

        return ModeChanged(mode=normalized)

    def run(self, user_input: str, *, resume: bool = False) -> Iterator[AgentEvent]:
        """Run the Agent loop for one user input."""
        if self._running:
            yield AgentFailed(message="Agent run is already in progress.", mode=self._mode)
            return
        if not self._config.enabled:
            yield AgentStopped(stop_reason="agent_disabled", mode=self._mode)
            return

        self._running = True
        consecutive_errors = 0
        if not resume:
            self._seen_call_ids.clear()
        final_text = ""
        made_progress = resume

        try:
            if not resume:
                self._conversation.add_user_message(user_input)
            yield AgentStarted(mode=self._mode)

            iteration = 0
            while True:
                if iteration >= self._config.max_iterations:
                    yield AgentStopped(stop_reason="max_iterations", mode=self._mode)
                    return

                iteration += 1
                iteration_started = time.monotonic()
                yield IterationStarted(iteration=iteration)

                try:
                    collected = yield from self._run_iteration(iteration)
                    self._validate_tool_calls(collected.tool_calls, self._seen_call_ids)
                    self._conversation.retry_pending = False
                    if collected.tool_calls:
                        self._conversation.add_assistant_tool_calls(
                            calls=[
                                {
                                    "call_id": call.call_id,
                                    "name": call.name,
                                    "arguments": call.arguments,
                                }
                                for call in collected.tool_calls
                            ],
                            text=collected.text,
                        )
                    elif collected.text:
                        self._conversation.add_assistant_message(collected.text)

                    yield ResponseCompleted(
                        iteration=iteration,
                        stop_reason=collected.stop_reason,
                        duration_ms=int((time.monotonic() - iteration_started) * 1000),
                        metadata=collected.metadata,
                    )
                    yield IterationCompleted(
                        iteration=iteration,
                        duration_ms=int((time.monotonic() - iteration_started) * 1000),
                    )
                    consecutive_errors = 0
                except CompactionError as exc:
                    self._conversation.retry_pending = True
                    yield AgentFailed(message=str(exc), mode=self._mode)
                    return
                except AgentFatalError as exc:
                    logger.exception("Fatal Agent state error")
                    if not made_progress:
                        self._conversation.rollback_last_user()
                    yield AgentFailed(message=str(exc), mode=self._mode)
                    return
                except (KeyboardInterrupt, asyncio.CancelledError):
                    if not made_progress:
                        self._conversation.rollback_last_user()
                    yield AgentCancelled(mode=self._mode)
                    return
                except _RETRYABLE_AGENT_ERRORS as exc:
                    logger.debug("Recoverable Agent iteration error", exc_info=True)
                    message = _public_error_message(exc)
                    consecutive_errors += 1
                    yield IterationFailed(iteration=iteration, message=message, retryable=True)
                    if consecutive_errors >= self._config.max_consecutive_errors:
                        if not made_progress:
                            self._conversation.rollback_last_user()
                        yield AgentStopped(
                            stop_reason="max_consecutive_errors",
                            mode=self._mode,
                        )
                        return
                    continue
                except _NON_RETRYABLE_AGENT_ERRORS as exc:
                    logger.debug("Non-retryable Agent iteration error", exc_info=True)
                    message = _public_error_message(exc)
                    if not made_progress:
                        self._conversation.rollback_last_user()
                    yield IterationFailed(iteration=iteration, message=message, retryable=False)
                    yield AgentFailed(message=message, mode=self._mode)
                    return
                except Exception as exc:
                    logger.debug("Recoverable Agent iteration error", exc_info=True)
                    message = _public_error_message(exc)
                    consecutive_errors += 1
                    yield IterationFailed(iteration=iteration, message=message, retryable=True)
                    if consecutive_errors >= self._config.max_consecutive_errors:
                        if not made_progress:
                            self._conversation.rollback_last_user()
                        yield AgentStopped(
                            stop_reason="max_consecutive_errors",
                            mode=self._mode,
                        )
                        return
                    continue

                final_text = collected.text
                made_progress = True
                if not collected.tool_calls:
                    if self._mode == "plan":
                        yield PlanGenerated(text=final_text)
                    yield AgentCompleted(final_text=final_text, mode=self._mode)
                    return

                yield ToolCallsDetected(iteration=iteration, count=len(collected.tool_calls))
                records = yield from self._execute_tools(collected.tool_calls, iteration)
                self._conversation.add_tool_result_messages(
                    [
                        {
                            "tool_call_id": record.message.tool_call_id,
                            "content": record.message.content,
                            "is_error": record.message.is_error,
                        }
                        for record in records
                    ]
                )
        except (KeyboardInterrupt, asyncio.CancelledError):
            if not made_progress:
                self._conversation.rollback_last_user()
            yield AgentCancelled(mode=self._mode)
        except Exception as exc:
            logger.exception("Fatal Agent run error")
            if not made_progress:
                self._conversation.rollback_last_user()
            yield AgentFailed(message=_public_error_message(exc), mode=self._mode)
        finally:
            self._running = False

    def _run_iteration(self, iteration: int) -> Iterator[AgentEvent | CollectedResponse]:
        collector = self._stream_collector_factory()
        tool_definitions = self._registry.to_api_tools(mode=self._mode)
        turn_reminders = build_plan_mode_reminders(iteration, mode=self._mode)
        environment = build_environment_context()
        messages = prepare_messages(
            self._conversation,
            self._client,
            tools=tool_definitions,
            environment=environment,
            reminders=turn_reminders,
        )

        for stream_event in self._client.stream_chat_events(
            messages,
            tool_definitions=tool_definitions,
            system_prompt=self._conversation.system_prompt,
            environment_context=environment,
            turn_reminders=list(turn_reminders),
        ):
            if isinstance(stream_event, ModelResponseStarted):
                yield ResponseStarted(iteration=iteration)
                continue
            for delta in collector.accept(stream_event):
                yield TextDelta(iteration=iteration, text=delta)

        try:
            collected = collector.finalize()
        except StreamCollectionError as exc:
            raise RuntimeError(str(exc)) from exc
        return collected

    def _execute_tools(
        self,
        calls: list[ToolUseComplete],
        iteration: int,
    ) -> Iterator[AgentEvent | list[ToolExecutionRecord]]:
        allowed_calls: list[ToolUseComplete] = []
        records: list[ToolExecutionRecord] = []
        original_indices: dict[str, int] = {}
        for original_index, call in enumerate(calls):
            original_indices[call.call_id] = original_index
            checked = self._check_permission(call)
            if checked.result.decision == PermissionDecision.DENY:
                records.append(_permission_record(call, checked.result, original_index))
                yield _tool_failed_event(iteration, call, checked.result.reason)
                continue
            if checked.result.decision == PermissionDecision.ASK:
                response = yield _permission_requested_event(checked, self._registry)
                if not isinstance(response, PermissionResponse):
                    response = PermissionResponse(
                        request_id=checked.request.request_id,
                        allowed=False,
                    )
                if response.request_id != checked.request.request_id:
                    raise AgentFatalError(
                        "Permission response request_id did not match pending request."
                    )
                yield PermissionResolved(
                    request_id=checked.request.request_id,
                    allowed=response.allowed,
                )
                if not response.allowed:
                    denied = replace(
                        checked.result,
                        decision=PermissionDecision.DENY,
                        reason_code="user_denied",
                        reason=f"User denied {call.name}.",
                    )
                    records.append(_permission_record(call, denied, original_index))
                    yield _tool_failed_event(iteration, call, denied.reason)
                    continue
                if response.remember_for_session:
                    self._remember_permission_for_session(checked)
            allowed_calls.append(
                ToolUseComplete(
                    call_id=call.call_id,
                    name=call.name,
                    arguments=checked.normalized_arguments or call.arguments,
                )
            )

        batches = partition_tool_calls(allowed_calls, self._registry, mode=self._mode)
        original_start_index = 0
        for batch_index, batch in enumerate(batches, start=1):
            try:
                batch_records, events = self._tool_executor.execute_batch(
                    batch,
                    iteration=iteration,
                    batch_index=batch_index,
                    original_start_index=original_start_index,
                    mode=self._mode,
                )
            except (KeyboardInterrupt, asyncio.CancelledError):
                raise
            records.extend(
                replace(record, original_index=original_indices[record.call.call_id])
                for record in batch_records
            )
            original_start_index += len(batch.calls)
            yield from events
        records.sort(key=lambda record: record.original_index)
        return records

    def _check_permission(self, call: ToolUseComplete) -> PermissionCheck:
        checker = self._permission_checker
        if checker is None:
            checker = PermissionChecker(
                registry=self._registry,
                workspace_root=self._fallback_workspace_root,
                mode=PermissionMode(self._mode),
            )
        else:
            checker = checker.with_mode(PermissionMode(self._mode))
        return checker.check_tool_call(call.call_id, call.name, call.arguments)

    def _remember_permission_for_session(self, checked: PermissionCheck) -> None:
        checker = self._permission_checker
        if checker is not None:
            checker.allow_for_session(checked)

    @staticmethod
    def _validate_tool_calls(calls: list, seen_call_ids: set[str]) -> None:
        for call in calls:
            if call.call_id in seen_call_ids:
                raise AgentFatalError(f"Duplicate tool call id: {call.call_id}")
            seen_call_ids.add(call.call_id)


def _public_error_message(exc: Exception) -> str:
    text = str(exc) or type(exc).__name__
    return text.split("Traceback", 1)[0].strip() or type(exc).__name__


def _permission_record(
    call: ToolUseComplete,
    permission,
    original_index: int,
) -> ToolExecutionRecord:
    result = build_permission_denied_result(call.name, permission)
    return ToolExecutionRecord(
        call=call,
        result=result,
        message=build_tool_result_message(call.call_id, result),
        original_index=original_index,
    )


def _tool_failed_event(iteration: int, call: ToolUseComplete, reason: str):
    from llm_cli.agent_events import ToolFailed

    return ToolFailed(
        iteration=iteration,
        batch_index=0,
        call_id=call.call_id,
        tool_name=call.name,
        result_summary=reason,
    )


def _permission_requested_event(
    checked: PermissionCheck,
    registry: ToolRegistry,
) -> PermissionRequested:
    redacted = _redact_arguments(checked.normalized_arguments or checked.request.arguments)
    preview = _summarize(redacted)
    paths = tuple(
        value.removeprefix("path=") for value in checked.result.details if value.startswith("path=")
    )
    source = "builtin"
    source_name = None
    remote_tool_name = None
    if registry.is_registered(checked.request.tool_name):
        tool = registry.get(checked.request.tool_name)
        source = getattr(tool, "source", "builtin")
        source_name = getattr(tool, "source_name", None)
        remote_tool_name = getattr(tool, "remote_tool_name", None)
    return PermissionRequested(
        request_id=checked.request.request_id,
        tool_call_id=checked.request.tool_call_id,
        tool_name=checked.request.tool_name,
        summary=", ".join(paths) or preview,
        reason=checked.result.reason,
        risk_level=checked.result.risk_level,
        arguments_preview=preview,
        arguments_redacted=redacted,
        source=source,
        source_name=source_name,
        remote_tool_name=remote_tool_name,
    )


def _redact_arguments(arguments: dict[str, Any]) -> dict[str, Any]:
    sensitive_markers = ("api_key", "authorization", "token", "password", "secret", "credential")
    redacted: dict[str, Any] = {}
    for key, value in arguments.items():
        lowered = key.lower()
        if any(marker in lowered for marker in sensitive_markers):
            redacted[key] = "[REDACTED]"
            continue
        if lowered == "content" and isinstance(value, str):
            redacted[key] = f"[content {len(value)} chars]"
            continue
        if isinstance(value, str) and len(value) > 500:
            redacted[key] = value[:500] + "...[truncated]"
            continue
        redacted[key] = value
    return redacted


def _summarize(value: object, *, max_chars: int = 400) -> str:
    import json

    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    text = value.replace("\n", "\\n")
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 3] + "..."


def _infer_workspace_root(registry: ToolRegistry) -> str:
    for tool in registry.list_all():
        resolver = getattr(tool, "_resolver", None)
        workspace_root = getattr(resolver, "workspace_root", None)
        if workspace_root is not None:
            return str(workspace_root)
    return "."
