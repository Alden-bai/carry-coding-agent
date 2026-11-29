"""Tests for Agent loop, stream collection, tool batching, and Plan Mode."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator, Mapping
from typing import Any

import pytest

from llm_cli.agent import Agent
from llm_cli.agent_config import AgentConfig
from llm_cli.agent_events import (
    AgentCancelled,
    AgentCompleted,
    AgentFailed,
    AgentStarted,
    AgentStopped,
    IterationFailed,
    ModeChanged,
    PlanGenerated,
    TextDelta,
    ToolBatchStarted,
    ToolCallsDetected,
    ToolFailed,
)
from llm_cli.conversation import Conversation
from llm_cli.errors import APIRequestError, NetworkError
from llm_cli.model_stream import (
    ModelResponseCompleted,
    ModelResponseStarted,
    ModelStreamEvent,
    ModelTextDelta,
    ModelToolCallDelta,
)
from llm_cli.stream_collector import StreamCollectionError, StreamCollector
from llm_cli.tool_batches import ToolBatchExecutor, partition_tool_calls
from llm_cli.tool_events import ToolUseComplete
from llm_cli.tools.base import BaseTool
from llm_cli.tools.errors import ToolErrorCode
from llm_cli.tools.registry import ToolRegistry, create_default_registry
from llm_cli.tools.result import ToolResult


def _tool_delta(index: int, call_id: str | None = None, name: str | None = None, args: str = ""):
    tool_call: dict[str, Any] = {"index": index, "type": "function", "function": {}}
    if call_id is not None:
        tool_call["id"] = call_id
    if name is not None:
        tool_call["function"]["name"] = name
    if args:
        tool_call["function"]["arguments"] = args
    return ModelToolCallDelta({"tool_calls": [tool_call]})


def _response(*events: ModelStreamEvent) -> list[ModelStreamEvent]:
    return [ModelResponseStarted(), *events, ModelResponseCompleted(True, "stop")]


def _tool_response(*events: ModelStreamEvent) -> list[ModelStreamEvent]:
    return [ModelResponseStarted(), *events, ModelResponseCompleted(True, "tool_calls")]


class FakeStreamClient:
    def __init__(self, responses: list[list[ModelStreamEvent] | BaseException]) -> None:
        self.responses = responses
        self.requests: list[list[dict]] = []
        self.tool_definitions: list[list[dict] | None] = []
        self.system_prompts: list[str | None] = []
        self.environment_contexts: list[Any] = []
        self.turn_reminders: list[list[Any]] = []

    def stream_chat_events(
        self,
        messages: list[dict],
        tool_definitions: list[dict] | None = None,
        system_prompt: str | None = None,
        environment_context: Any | None = None,
        conversation_reminders: list[Any] | None = None,
        turn_reminders: list[Any] | None = None,
    ) -> Iterator[ModelStreamEvent]:
        self.requests.append(messages)
        self.tool_definitions.append(tool_definitions)
        self.system_prompts.append(system_prompt)
        self.environment_contexts.append(environment_context)
        self.turn_reminders.append(turn_reminders or [])
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        yield from response


class SafeEchoTool(BaseTool):
    name = "safe_echo"
    description = "Safe echo"
    concurrency = "safe"
    allowed_modes = frozenset({"normal", "plan"})
    input_schema = {
        "type": "object",
        "properties": {"value": {"type": "string"}},
        "required": ["value"],
        "additionalProperties": False,
    }

    def _execute(self, arguments: Mapping[str, Any]) -> ToolResult:
        return ToolResult.ok(self.name, str(arguments["value"]))


class SerialEchoTool(SafeEchoTool):
    name = "serial_echo"
    concurrency = "serial"
    allowed_modes = frozenset({"normal"})


class BlockingSafeTool(SafeEchoTool):
    name = "blocking_safe"

    def __init__(
        self,
        gate: threading.Event,
        state: dict[str, Any],
        ready: threading.Event,
    ) -> None:
        self._gate = gate
        self._state = state
        self._ready = ready

    def _execute(self, arguments: Mapping[str, Any]) -> ToolResult:
        with self._state["lock"]:
            self._state["active"] += 1
            self._state["peak"] = max(self._state["peak"], self._state["active"])
            if self._state["active"] == 2:
                self._ready.set()
        self._gate.wait(timeout=5)
        with self._state["lock"]:
            self._state["active"] -= 1
        return ToolResult.ok(self.name, str(arguments["value"]))


class InterruptTool(SafeEchoTool):
    name = "interrupt"
    concurrency = "serial"

    def _execute(self, arguments: Mapping[str, Any]) -> ToolResult:
        raise KeyboardInterrupt


def _registry_with_echo() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(SafeEchoTool())
    registry.register(SerialEchoTool())
    return registry


def _agent(
    client: FakeStreamClient,
    registry: ToolRegistry,
    *,
    config: AgentConfig | None = None,
) -> Agent:
    return Agent(
        client=client,
        registry=registry,
        config=config or AgentConfig(max_iterations=5),
        conversation=Conversation(system_prompt="S"),
    )


def test_stream_collector_text_unicode_repeated_finalize_and_stop_reason():
    collector = StreamCollector()
    assert collector.accept(ModelTextDelta("你")) == ["你"]
    assert collector.accept(ModelTextDelta("好")) == ["好"]
    collector.accept(ModelResponseCompleted(True, "stop", {"usage": {"tokens": 1}}))
    collected = collector.finalize()
    assert collected.text == "你好"
    assert collected.stop_reason == "stop"
    assert collected.metadata["usage"]["tokens"] == 1
    assert collector.finalize() is collected


def test_stream_collector_interleaved_tool_json_and_incomplete_json():
    collector = StreamCollector()
    collector.accept(ModelTextDelta("checking"))
    collector.accept(_tool_delta(0, "call_a", "safe_echo", '{"value"'))
    collector.accept(_tool_delta(1, "call_b", "safe_echo", '{"value":"b"}'))
    collector.accept(_tool_delta(0, args=':"a"}'))
    collector.accept(ModelResponseCompleted(True, "tool_calls"))
    collected = collector.finalize()
    assert collected.text == "checking"
    assert [call.call_id for call in collected.tool_calls] == ["call_a", "call_b"]
    assert collected.tool_calls[0].arguments == {"value": "a"}

    broken = StreamCollector()
    broken.accept(_tool_delta(0, "bad", "safe_echo", "{"))
    broken.accept(ModelResponseCompleted(True, "stop"))
    with pytest.raises(StreamCollectionError):
        broken.finalize()


def test_partition_tool_calls_safe_serial_disabled_unknown_and_mode(tmp_path):
    registry = _registry_with_echo()
    registry.disable("safe_echo")
    calls = [
        ToolUseComplete("1", "safe_echo", {"value": "a"}),
        ToolUseComplete("2", "serial_echo", {"value": "b"}),
        ToolUseComplete("3", "missing", {}),
    ]
    assert [batch.concurrency for batch in partition_tool_calls(calls, registry)] == [
        "serial",
        "serial",
        "serial",
    ]

    default = create_default_registry(tmp_path)
    mixed = [
        ToolUseComplete("r", "read_file", {"path": "x"}),
        ToolUseComplete("g", "grep", {"query": "x"}),
        ToolUseComplete("w", "write_file", {"path": "x", "content": "y"}),
        ToolUseComplete("glob", "glob", {"pattern": "*"}),
        ToolUseComplete("b", "bash", {"command": "echo ok"}),
    ]
    normal = partition_tool_calls(mixed, default)
    assert [batch.concurrency for batch in normal] == ["safe", "serial", "safe", "serial"]
    plan = partition_tool_calls(mixed, default, mode="plan")
    assert [batch.concurrency for batch in plan] == ["safe", "serial", "safe", "serial"]


def test_tool_batch_executor_bounded_parallel_and_order():
    gate = threading.Event()
    ready = threading.Event()
    state: dict[str, Any] = {"active": 0, "peak": 0, "lock": threading.Lock()}
    registry = ToolRegistry()
    registry.register(BlockingSafeTool(gate, state, ready))
    calls = [
        ToolUseComplete("1", "blocking_safe", {"value": "a"}),
        ToolUseComplete("2", "blocking_safe", {"value": "b"}),
        ToolUseComplete("3", "blocking_safe", {"value": "c"}),
    ]
    batch = partition_tool_calls(calls, registry)[0]
    executor = ToolBatchExecutor(registry, max_parallel_tools=2)
    output: dict[str, Any] = {}
    worker = threading.Thread(
        target=lambda: output.update(
            result=executor.execute_batch(
                batch,
                iteration=1,
                batch_index=1,
                original_start_index=0,
                mode="normal",
            )
        )
    )
    worker.start()
    assert ready.wait(timeout=5)
    assert state["peak"] == 2
    gate.set()
    worker.join(timeout=5)
    assert not worker.is_alive()
    records, events = output["result"]
    assert [record.call.call_id for record in records] == ["1", "2", "3"]
    assert any(
        isinstance(event, ToolBatchStarted) and event.concurrency == "safe" for event in events
    )


def test_agent_pure_text_event_order_and_conversation():
    client = FakeStreamClient([_response(ModelTextDelta("hello"), ModelTextDelta(" world"))])
    agent = _agent(client, _registry_with_echo())
    events = list(agent.run("hi"))
    assert [type(event) for event in events[:4]] == [
        AgentStarted,
        type(events[1]),
        type(events[2]),
        TextDelta,
    ]
    assert isinstance(events[-1], AgentCompleted)
    assert [event.text for event in events if isinstance(event, TextDelta)] == ["hello", " world"]
    assert [message.role for message in agent._conversation.messages] == [  # noqa: SLF001
        "system",
        "user",
        "assistant",
    ]


def test_agent_single_tool_two_rounds_and_message_order(tmp_path):
    (tmp_path / "a.txt").write_text("from file", encoding="utf-8")
    registry = create_default_registry(tmp_path)
    client = FakeStreamClient(
        [
            _tool_response(_tool_delta(0, "call_1", "read_file", '{"path":"a.txt"}')),
            _response(ModelTextDelta("done")),
        ]
    )
    conversation = Conversation(system_prompt="S")
    agent = Agent(
        client=client,
        registry=registry,
        config=AgentConfig(max_iterations=3, default_mode="normal"),
        conversation=conversation,
    )
    events = list(agent.run("read it"))
    assert any(isinstance(event, ToolCallsDetected) for event in events)
    assert isinstance(events[-1], AgentCompleted)
    assert len(client.requests) == 2
    assert [message.role for message in conversation.messages] == [
        "system",
        "user",
        "assistant",
        "user",
        "assistant",
    ]
    api_messages = conversation.as_api_messages()
    assert api_messages[2]["tool_calls"][0]["id"] == "call_1"
    assert api_messages[3]["role"] == "tool"
    assert "from file" in api_messages[3]["content"]


def test_agent_write_file_tool_result_exposes_written_content_for_final_answer(tmp_path):
    registry = create_default_registry(tmp_path)
    client = FakeStreamClient(
        [
            _tool_response(
                _tool_delta(
                    0,
                    "call_1",
                    "write_file",
                    '{"path":"bjx.txt","content":"白家璇最帅"}',
                )
            ),
            _response(ModelTextDelta("白家璇最帅")),
        ]
    )
    conversation = Conversation(system_prompt="S")
    agent = Agent(
        client=client,
        registry=registry,
        config=AgentConfig(max_iterations=3, default_mode="normal"),
        conversation=conversation,
    )
    events = list(agent.run("新建并输出"))
    assert (tmp_path / "bjx.txt").read_text(encoding="utf-8") == "白家璇最帅"
    tool_payload = json.loads(conversation.as_api_messages()[3]["content"])
    assert tool_payload["metadata"]["content_preview"] == "白家璇最帅"
    assert [event.text for event in events if isinstance(event, TextDelta)][-1] == "白家璇最帅"


def test_agent_max_iterations_stops_after_tool_result_without_extra_request(tmp_path):
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    client = FakeStreamClient(
        [_tool_response(_tool_delta(0, "call_1", "read_file", '{"path":"a.txt"}'))]
    )
    agent = _agent(client, create_default_registry(tmp_path), config=AgentConfig(max_iterations=1))
    events = list(agent.run("read"))
    assert isinstance(events[-1], AgentStopped)
    assert events[-1].stop_reason == "max_iterations"
    assert len(client.requests) == 1


def test_agent_consecutive_errors_reset_after_successful_iteration():
    client = FakeStreamClient(
        [
            RuntimeError("temporary"),
            _tool_response(_tool_delta(0, "call_1", "missing", "{}")),
            RuntimeError("again"),
            RuntimeError("again"),
        ]
    )
    agent = _agent(
        client,
        _registry_with_echo(),
        config=AgentConfig(max_iterations=5, max_consecutive_errors=2),
    )
    events = list(agent.run("go"))
    assert isinstance(events[-1], AgentStopped)
    assert events[-1].stop_reason == "max_consecutive_errors"
    assert len(client.requests) == 4
    assert any(isinstance(event, IterationFailed) and "again" in event.message for event in events)


def test_agent_non_retryable_request_error_is_visible_and_rolls_back_user():
    client = FakeStreamClient([APIRequestError("bad request from provider")])
    conversation = Conversation(system_prompt="S")
    agent = Agent(
        client=client,
        registry=_registry_with_echo(),
        config=AgentConfig(max_iterations=5),
        conversation=conversation,
    )

    events = list(agent.run("你是谁"))

    failed = [event for event in events if isinstance(event, IterationFailed)]
    assert failed
    assert failed[0].retryable is False
    assert "bad request from provider" in failed[0].message
    assert isinstance(events[-1], AgentFailed)
    assert conversation.messages == [conversation.messages[0]]


def test_agent_recoverable_errors_are_visible_and_roll_back_when_exhausted():
    client = FakeStreamClient([NetworkError("offline"), NetworkError("still offline")])
    conversation = Conversation(system_prompt="S")
    agent = Agent(
        client=client,
        registry=_registry_with_echo(),
        config=AgentConfig(max_iterations=5, max_consecutive_errors=2),
        conversation=conversation,
    )

    events = list(agent.run("hi"))

    failed = [event for event in events if isinstance(event, IterationFailed)]
    assert [event.retryable for event in failed] == [True, True]
    assert "offline" in failed[0].message
    assert isinstance(events[-1], AgentStopped)
    assert events[-1].stop_reason == "max_consecutive_errors"
    assert conversation.messages == [conversation.messages[0]]


def test_agent_cancel_and_fatal_duplicate_call_id():
    cancelled = _agent(FakeStreamClient([KeyboardInterrupt()]), _registry_with_echo())
    assert any(isinstance(event, AgentCancelled) for event in cancelled.run("hi"))

    duplicate = FakeStreamClient(
        [
            _tool_response(_tool_delta(0, "call_1", "missing", "{}")),
            _tool_response(_tool_delta(0, "call_1", "missing", "{}")),
        ]
    )
    events = list(_agent(duplicate, _registry_with_echo()).run("hi"))
    assert isinstance(events[-1], AgentFailed)
    assert "Duplicate tool call id" in events[-1].message


def test_agent_tool_phase_cancel():
    registry = ToolRegistry()
    registry.register(InterruptTool())
    client = FakeStreamClient(
        [_tool_response(_tool_delta(0, "call_1", "interrupt", '{"value":"x"}'))]
    )
    events = list(_agent(client, registry).run("interrupt"))
    assert any(isinstance(event, AgentCancelled) for event in events)


def test_plan_mode_filters_tools_rejects_write_and_generates_plan(tmp_path):
    registry = create_default_registry(tmp_path)
    client = FakeStreamClient(
        [
            _tool_response(
                _tool_delta(0, "call_write", "write_file", '{"path":"x.txt","content":"x"}')
            ),
            _response(ModelTextDelta("Plan:\n1. Inspect files\n2. Test")),
        ]
    )
    conversation = Conversation(system_prompt="S")
    agent = Agent(
        client=client,
        registry=registry,
        config=AgentConfig(max_iterations=3),
        conversation=conversation,
    )
    assert isinstance(agent.set_mode("plan"), ModeChanged)
    events = list(agent.run("make a plan"))
    assert [tool["name"] for tool in client.tool_definitions[0]] == [
        "glob",
        "grep",
        "read_file",
    ]
    tool_content = conversation.as_api_messages()[3]["content"]
    payload = json.loads(tool_content)
    assert payload["success"] is False
    assert payload["metadata"]["error_code"] == "permission_denied"
    assert payload["metadata"]["reason_code"] == ToolErrorCode.TOOL_NOT_ALLOWED_IN_MODE
    assert any(isinstance(event, ToolFailed) for event in events)
    assert any(isinstance(event, PlanGenerated) for event in events)
    assert isinstance(events[-1], AgentCompleted)


def test_plan_mode_reminder_schedule_and_system_stability(tmp_path):
    registry = create_default_registry(tmp_path)
    client = FakeStreamClient(
        [
            _tool_response(_tool_delta(0, "call_1", "read_file", '{"path":"missing.txt"}')),
            _tool_response(_tool_delta(0, "call_2", "read_file", '{"path":"missing.txt"}')),
            _tool_response(_tool_delta(0, "call_3", "read_file", '{"path":"missing.txt"}')),
            _tool_response(_tool_delta(0, "call_4", "read_file", '{"path":"missing.txt"}')),
            _response(ModelTextDelta("Plan:\n1. inspect")),
        ]
    )
    conversation = Conversation(system_prompt="S")
    agent = Agent(
        client=client,
        registry=registry,
        config=AgentConfig(max_iterations=5),
        conversation=conversation,
    )
    agent.set_mode("plan")
    events = list(agent.run("make a plan"))
    assert isinstance(events[-1], AgentCompleted)
    assert client.system_prompts == ["S", "S", "S", "S", "S"]
    assert [len(reminders) for reminders in client.turn_reminders] == [1, 0, 0, 0, 1]
    assert "<system-reminder>" in client.turn_reminders[0][0].render()
    assert all("Plan Mode" not in str(prompt) for prompt in client.system_prompts)


def test_do_mode_stops_plan_reminder_without_replaying_input(tmp_path):
    client = FakeStreamClient([_response(ModelTextDelta("done"))])
    agent = _agent(client, create_default_registry(tmp_path))
    agent.set_mode("plan")
    agent.set_mode("normal")
    events = list(agent.run("execute now"))
    assert isinstance(events[-1], AgentCompleted)
    assert client.turn_reminders == [[]]


def test_agent_reentry_guard_and_serialization_failure():
    agent = _agent(FakeStreamClient([]), _registry_with_echo())
    agent._running = True  # noqa: SLF001
    assert isinstance(list(agent.run("hi"))[-1], AgentFailed)

    class BrokenConversation(Conversation):
        def as_api_messages(self) -> list[dict[str, Any]]:
            raise TypeError("not serializable")

    broken = Agent(
        client=FakeStreamClient([_response(ModelTextDelta("never"))]),
        registry=_registry_with_echo(),
        config=AgentConfig(),
        conversation=BrokenConversation(system_prompt="S"),
    )
    events = list(broken.run("hi"))
    assert isinstance(events[-1], AgentFailed)
    assert "serialized" in events[-1].message
