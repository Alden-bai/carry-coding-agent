"""Tool call partitioning and bounded batch execution."""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from llm_cli.agent_config import AgentMode, ToolConcurrency
from llm_cli.agent_events import (
    AgentEvent,
    ToolBatchCompleted,
    ToolBatchStarted,
    ToolCompleted,
    ToolFailed,
    ToolStarted,
)
from llm_cli.tool_events import ToolUseComplete
from llm_cli.tool_messages import ToolResultMessage, build_tool_result_message
from llm_cli.tools.registry import ToolRegistry
from llm_cli.tools.result import ToolResult


@dataclass(frozen=True, slots=True)
class ToolExecutionBatch:
    calls: list[ToolUseComplete]
    concurrency: ToolConcurrency


@dataclass(frozen=True, slots=True)
class ToolExecutionRecord:
    call: ToolUseComplete
    result: ToolResult
    message: ToolResultMessage
    original_index: int


def partition_tool_calls(
    calls: list[ToolUseComplete],
    registry: ToolRegistry,
    *,
    mode: AgentMode = "normal",
) -> list[ToolExecutionBatch]:
    """Partition calls into concurrent safe batches and single-call serial batches."""
    batches: list[ToolExecutionBatch] = []
    current_safe: list[ToolUseComplete] = []

    def flush_safe() -> None:
        nonlocal current_safe
        if current_safe:
            batches.append(ToolExecutionBatch(calls=current_safe, concurrency="safe"))
            current_safe = []

    for call in calls:
        concurrency = _effective_concurrency(call, registry, mode)
        if concurrency == "safe":
            current_safe.append(call)
            continue
        flush_safe()
        batches.append(ToolExecutionBatch(calls=[call], concurrency="serial"))

    flush_safe()
    return batches


class ToolBatchExecutor:
    """Execute tool batches with bounded safe concurrency and serial isolation."""

    def __init__(self, registry: ToolRegistry, *, max_parallel_tools: int) -> None:
        if max_parallel_tools < 1:
            raise ValueError("max_parallel_tools must be at least 1")
        self._registry = registry
        self._max_parallel_tools = max_parallel_tools

    def execute_batch(
        self,
        batch: ToolExecutionBatch,
        *,
        iteration: int,
        batch_index: int,
        original_start_index: int,
        mode: AgentMode,
    ) -> tuple[list[ToolExecutionRecord], list[AgentEvent]]:
        started_at = time.monotonic()
        events: list[AgentEvent] = [
            ToolBatchStarted(
                iteration=iteration,
                batch_index=batch_index,
                concurrency=batch.concurrency,
                call_count=len(batch.calls),
            )
        ]
        for call in batch.calls:
            events.append(
                ToolStarted(
                    iteration=iteration,
                    batch_index=batch_index,
                    call_id=call.call_id,
                    tool_name=call.name,
                    arguments_summary=_summarize(call.arguments),
                )
            )

        if batch.concurrency == "safe":
            records = self._execute_safe(batch.calls, original_start_index, mode)
        else:
            records = self._execute_serial(batch.calls, original_start_index, mode)

        for record in records:
            event_cls = ToolCompleted if record.result.success else ToolFailed
            events.append(
                event_cls(
                    iteration=iteration,
                    batch_index=batch_index,
                    call_id=record.call.call_id,
                    tool_name=record.call.name,
                    result_summary=_summarize_result(record.result),
                    duration_ms=record.result.duration_ms,
                )
            )

        events.append(
            ToolBatchCompleted(
                iteration=iteration,
                batch_index=batch_index,
                concurrency=batch.concurrency,
                duration_ms=int((time.monotonic() - started_at) * 1000),
            )
        )
        return records, events

    def _execute_safe(
        self,
        calls: list[ToolUseComplete],
        original_start_index: int,
        mode: AgentMode,
    ) -> list[ToolExecutionRecord]:
        max_workers = min(self._max_parallel_tools, len(calls))
        records: list[ToolExecutionRecord] = []
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            for chunk_start in range(0, len(calls), max_workers):
                chunk = calls[chunk_start : chunk_start + max_workers]
                futures = [
                    executor.submit(
                        self._execute_one,
                        call,
                        original_start_index + chunk_start + index,
                        mode,
                    )
                    for index, call in enumerate(chunk)
                ]
                records.extend(future.result() for future in futures)
        return records

    def _execute_serial(
        self,
        calls: list[ToolUseComplete],
        original_start_index: int,
        mode: AgentMode,
    ) -> list[ToolExecutionRecord]:
        return [
            self._execute_one(call, original_start_index + index, mode)
            for index, call in enumerate(calls)
        ]

    def _execute_one(
        self,
        call: ToolUseComplete,
        original_index: int,
        mode: AgentMode,
    ) -> ToolExecutionRecord:
        result = self._registry.execute(call.name, call.arguments, mode=mode)
        return ToolExecutionRecord(
            call=call,
            result=result,
            message=build_tool_result_message(call.call_id, result),
            original_index=original_index,
        )


def _effective_concurrency(
    call: ToolUseComplete,
    registry: ToolRegistry,
    mode: AgentMode,
) -> ToolConcurrency:
    if not registry.is_registered(call.name):
        return "serial"
    if not registry.is_enabled(call.name):
        return "serial"
    if not registry.is_allowed_in_mode(call.name, mode):
        return "serial"
    return registry.get(call.name).concurrency


def _summarize(value: object, *, max_chars: int = 160) -> str:
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    text = value.replace("\n", "\\n")
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 3] + "..."


def _summarize_result(result: ToolResult) -> str:
    if result.success:
        return _summarize(result.output)
    return _summarize(result.error or "Tool failed")
