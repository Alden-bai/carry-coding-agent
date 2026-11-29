"""Serial local tool execution coordination."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from llm_cli.tool_events import ToolUseComplete
from llm_cli.tool_messages import ToolResultMessage, build_tool_result_message
from llm_cli.tools.registry import ToolRegistry
from llm_cli.tools.result import ToolResult

ToolStartCallback = Callable[[ToolUseComplete], None]
ToolFinishCallback = Callable[[ToolUseComplete, ToolResult], None]


@dataclass(frozen=True, slots=True)
class ToolExecutionRecord:
    call: ToolUseComplete
    result: ToolResult
    message: ToolResultMessage


def execute_tool_calls_serially(
    calls: list[ToolUseComplete],
    registry: ToolRegistry,
    *,
    on_start: ToolStartCallback | None = None,
    on_finish: ToolFinishCallback | None = None,
) -> list[ToolExecutionRecord]:
    """Execute parsed tool calls in order and build result messages."""
    records: list[ToolExecutionRecord] = []
    for call in calls:
        if on_start:
            on_start(call)
        result = registry.execute(call.name, call.arguments)
        if on_finish:
            on_finish(call, result)
        records.append(
            ToolExecutionRecord(
                call=call,
                result=result,
                message=build_tool_result_message(call.call_id, result),
            )
        )
    return records
