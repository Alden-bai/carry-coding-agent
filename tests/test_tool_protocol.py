"""Tests for tool stream parsing and tool result messages."""

from __future__ import annotations

import json

import httpx
import pytest

from llm_cli.client import LLMClient
from llm_cli.config import Settings
from llm_cli.conversation import Conversation, Message
from llm_cli.tool_events import ToolCallStreamParser
from llm_cli.tool_messages import build_tool_result_message, to_openai_tools
from llm_cli.tools.result import ToolResult


def _tool_delta(index: int, call_id: str | None = None, name: str | None = None, args: str = ""):
    tool_call: dict = {"index": index, "type": "function", "function": {}}
    if call_id is not None:
        tool_call["id"] = call_id
    if name is not None:
        tool_call["function"]["name"] = name
    if args:
        tool_call["function"]["arguments"] = args
    return {"choices": [{"delta": {"tool_calls": [tool_call]}, "index": 0}]}


def _finish_tool_calls():
    return {"choices": [{"delta": {}, "index": 0, "finish_reason": "tool_calls"}]}


def _content(text: str):
    return {"choices": [{"delta": {"content": text}, "index": 0}]}


def _stream_response(chunks: list[dict | None]) -> httpx.Response:
    lines: list[str] = []
    for chunk in chunks:
        if chunk is None:
            lines.append("data: [DONE]\n\n")
        else:
            lines.append(f"data: {json.dumps(chunk)}\n\n")
    return httpx.Response(
        status_code=200,
        content="".join(lines).encode("utf-8"),
        request=httpx.Request("POST", "https://api.example.com/chat/completions"),
    )


def test_tool_result_message_success_failure_and_api_conversion():
    ok = build_tool_result_message("call_1", ToolResult.ok("read_file", "你好"))
    assert not ok.is_error
    payload = json.loads(ok.content)
    assert payload["success"] is True
    assert payload["output"] == "你好"
    assert ok.to_api_message() == {
        "role": "tool",
        "tool_call_id": "call_1",
        "content": ok.content,
    }
    failed = build_tool_result_message(
        "call_2", ToolResult.fail("read_file", "missing", metadata={"error_code": "x"})
    )
    assert failed.is_error
    assert "traceback" not in failed.content.lower()


def test_tool_definition_protocol_conversion():
    converted = to_openai_tools(
        [{"name": "x", "description": "desc", "input_schema": {"type": "object"}}]
    )
    assert converted == [
        {
            "type": "function",
            "function": {
                "name": "x",
                "description": "desc",
                "parameters": {"type": "object"},
            },
        }
    ]
    assert to_openai_tools([]) == []


@pytest.mark.parametrize(
    "fragments",
    [
        ['{"path":"a.txt"}'],
        ['{"path":', '"a.txt"}'],
        list('{"path":"a.txt"}'),
        ['{"text":"你', '好 \\"x\\"","items":[1,2]}'],
    ],
)
def test_tool_json_fragment_parsing(fragments):
    parser = ToolCallStreamParser()
    parser.process_delta(_tool_delta(0, "call_1", "read_file", fragments[0])["choices"][0]["delta"])
    for fragment in fragments[1:]:
        parser.process_delta(_tool_delta(0, args=fragment)["choices"][0]["delta"])
    parser.complete_all()
    assert parser.errors == []
    assert parser.completed[0].call_id == "call_1"
    assert isinstance(parser.completed[0].arguments, dict)


def test_tool_json_interleaved_call_ids_invalid_and_unfinished():
    parser = ToolCallStreamParser()
    parser.process_delta(_tool_delta(0, "call_a", "read_file", '{"path"')["choices"][0]["delta"])
    parser.process_delta(_tool_delta(1, "call_b", "grep", '{"query":"x"}')["choices"][0]["delta"])
    parser.process_delta(_tool_delta(0, args=':"a.txt"}')["choices"][0]["delta"])
    parser.complete("call_b")
    parser.complete("call_a")
    assert [call.call_id for call in parser.completed] == ["call_b", "call_a"]
    parser.complete("call_a")
    assert parser.errors[-1].call_id == "call_a"

    invalid = ToolCallStreamParser()
    invalid.process_delta(_tool_delta(0, "bad", "read_file", "{")["choices"][0]["delta"])
    invalid.complete_all()
    assert invalid.errors[0].error.startswith("Invalid tool arguments JSON")

    unfinished = ToolCallStreamParser()
    unfinished.process_delta(_tool_delta(0, "open", "read_file", '{"path"')["choices"][0]["delta"])
    unfinished.finish()
    assert unfinished.errors[0].call_id == "open"


def test_conversation_stores_tool_blocks_and_serializes_to_api_messages():
    conv = Conversation(system_prompt="S")
    conv.add_user_message("Q")
    conv.add_assistant_tool_call(call_id="call_1", name="read_file", arguments={"path": "a"})
    conv.add_tool_result_message(tool_call_id="call_1", content='{"success":true}', is_error=False)
    api = conv.as_api_messages()
    assert api[2]["role"] == "assistant"
    assert api[2]["tool_calls"][0]["id"] == "call_1"
    assert api[3] == {"role": "tool", "tool_call_id": "call_1", "content": '{"success":true}'}
    assert (
        Message(role="assistant", content=[{"type": "text", "text": "x"}]).content[0]["text"] == "x"
    )
    with pytest.raises(TypeError):
        Message(role="user", content=123)  # type: ignore[arg-type]


def test_client_sends_tools_and_parses_text_plus_tool_calls():
    captured: dict = {}

    def handler(request):
        captured.update(json.loads(request.content))
        return _stream_response(
            [
                _content("I will read."),
                _tool_delta(0, "call_1", "read_file", '{"path"'),
                _tool_delta(0, args=':"a.txt"}'),
                _finish_tool_calls(),
                None,
            ]
        )

    client = LLMClient(
        Settings(api_key="sk-test", model="m"),
        transport=httpx.MockTransport(handler),
    )
    result = client.chat_structured(
        [{"role": "user", "content": "read"}],
        tool_definitions=[
            {"name": "read_file", "description": "Read", "input_schema": {"type": "object"}}
        ],
    )
    assert captured["tools"][0] == {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read",
            "parameters": {"type": "object"},
        },
    }
    assert result.text == "I will read."
    assert result.tool_calls[0].arguments == {"path": "a.txt"}
    assert result.is_complete is True


def test_client_pure_text_regression_omits_empty_tools():
    captured: dict = {}

    def handler(request):
        captured.update(json.loads(request.content))
        return _stream_response([_content("ok"), None])

    client = LLMClient(
        Settings(api_key="sk-test", model="m"),
        transport=httpx.MockTransport(handler),
    )
    text, complete = client.chat([{"role": "user", "content": "hi"}], tool_definitions=[])
    assert text == "ok"
    assert complete is True
    assert "tools" not in captured
