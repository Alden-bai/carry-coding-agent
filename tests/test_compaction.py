"""Exercise self-summarization through both CLI request paths, with an offline provider."""

import json

import httpx
import pytest

from llm_cli.agent import Agent
from llm_cli.agent_config import AgentConfig
from llm_cli.app import App
from llm_cli.client import LLMClient
from llm_cli.commands import format_status, parse_input
from llm_cli.config import ConfigError, Settings, load_settings
from llm_cli.conversation import Conversation
from llm_cli.tools.registry import create_default_registry


def response(text="", *, calls=(), reason="stop", done=True):
    delta = {"content": text}
    if calls:
        delta["tool_calls"] = [
            {
                "index": i,
                "id": call_id,
                "type": "function",
                "function": {"name": "read_file", "arguments": json.dumps({"path": path})},
            }
            for i, (call_id, path) in enumerate(calls)
        ]
        reason = "tool_calls"
    packet = json.dumps({"choices": [{"delta": delta, "finish_reason": reason}]})
    body = f"data: {packet}\n\n" + ("data: [DONE]\n\n" if done else "")
    return httpx.Response(200, text=body)


def app_with_responses(tmp_path, responses, *, threshold=350, agent=False):
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        reply = responses.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply

    settings = Settings(
        model="session-model",
        api_key="test",
        system_prompt="系统指令",
        max_context_messages=2,
        workspace_root=str(tmp_path),
        agent=AgentConfig(enabled=agent),
        compaction_threshold_tokens=threshold,
    )
    app = App()
    app.settings = settings
    app.conversation = Conversation(
        settings.system_prompt, _max_context=2, compaction_threshold_tokens=threshold
    )
    app.client = LLMClient(settings, transport=httpx.MockTransport(respond))
    if agent:
        app.tool_registry = create_default_registry(
            tmp_path, disabled_tools=["bash", "glob", "grep", "write_file", "edit_file"]
        )
        app.agent = Agent(
            client=app.client,
            config=settings.agent,
            conversation=app.conversation,
            registry=app.tool_registry,
        )
    return app, requests


def test_chat_successive_summaries_and_session_reset(tmp_path):
    rule = "只改文档，保留接口。"
    app, requests = app_with_responses(
        tmp_path,
        [
            response("检查完成" * 180),
            response(rule),
            response("已修改说明" * 180),
            response(rule + "已更新说明。"),
            response("完成。"),
        ],
    )
    app._send_message(rule)
    assert len(requests) == 1
    app._send_message("继续修改说明")
    app._send_message("复查修改")
    assert len(requests) == 5
    assert all(p["model"] == "session-model" for p in requests)
    assert all("tools" not in requests[i] for i in (1, 3))
    assert {request["model"] for request in requests} == {"session-model"}
    first, second = [json.loads(requests[i]["messages"][-1]["content"]) for i in (1, 3)]
    assert first["history"][0]["content"] == rule
    assert rule in second["history"][0]["content"]
    assert second["history"][-1]["content"].startswith("已修改说明")
    final = requests[-1]["messages"]
    assert [m["role"] for m in final] == ["system", "user", "assistant", "user"]
    assert final[0]["content"] == "系统指令"
    assert final[2]["content"].endswith(rule + "已更新说明。")
    assert final[-1]["content"] == app.conversation.last_user_input == "复查修改"
    status = format_status(app.settings, app.conversation)
    assert "350 estimated tokens" in status and "Compactions:  2" in status
    app._dispatch(parse_input("/clear"))
    assert app.conversation.compaction_count == 0
    assert app.conversation.last_user_input is None


@pytest.mark.parametrize(
    "failed",
    [
        response("unfinished", done=False),
        response(" "),
        response("partial", reason="length"),
        response("long" * 1000),
        response(calls=[("bad", "x")]),
        httpx.Response(500),
        KeyboardInterrupt(),
    ],
)
def test_failure_keeps_history_for_retry(tmp_path, failed):
    app, requests = app_with_responses(tmp_path, [failed, response("交接"), response("成功")])
    conv = app.conversation
    conv.add_user_message("第一问")
    conv.add_assistant_message("先前记录" * 250)
    before = conv.messages
    app._send_message("第二问")
    assert conv.messages[:-1] == before
    assert conv.compaction_count == 0 and conv.retry_pending
    app._dispatch(parse_input("/retry"))
    assert requests[0]["messages"] == requests[1]["messages"]
    assert [m["content"] for m in requests[-1]["messages"]].count("第二问") == 1
    assert conv.compaction_count == 1 and not conv.retry_pending
    app._dispatch(parse_input("/system 新系统"))
    assert conv.compaction_count == 0 and conv.last_user_input is None
    assert conv.as_api_messages() == [{"role": "system", "content": "新系统"}]


def test_parallel_tool_batch_survives_summary_failure_and_retry(tmp_path):
    for name in ("a", "b"):
        (tmp_path / name).write_text(name * 1400)
    app, requests = app_with_responses(
        tmp_path,
        [
            response(calls=[("first", "a"), ("second", "b")]),
            response("partial", done=False),
            response("保留接口；已读文件。"),
            response("完成"),
        ],
        threshold=1500,
        agent=True,
    )
    # Both the old history and the protected tool batch fit separately.
    conv = app.conversation
    conv.add_user_message("保留接口")
    conv.add_assistant_message("x" * 3800)
    app._send_message("检查文件")
    assert conv.retry_pending and conv.compaction_count == 0
    original = conv.as_api_messages()[-3:]
    assert [m["role"] for m in original] == ["assistant", "tool", "tool"]
    for name in ("a", "b"):
        (tmp_path / name).write_text("changed after tool execution")
    app._dispatch(parse_input("/retry"))
    assert len(requests) == 4
    assert "tools" in requests[0] and "tools" in requests[3]
    assert "tools" not in requests[1] and "tools" not in requests[2]
    assert conv.compaction_count == 1 and not conv.retry_pending
    assert requests[-1]["messages"][-3:] == original
    assert requests[-1]["messages"][-4] == {"role": "user", "content": "检查文件"}
    for message, call_id, content in zip(original[1:], ("first", "second"), ("a", "b")):
        assert message["tool_call_id"] == call_id
        assert content * 50 in message["content"]


def test_long_single_turn_compacts_earlier_tool_batches(tmp_path):
    app, requests = app_with_responses(
        tmp_path,
        [
            response(calls=[("old", "large")]),
            response(calls=[("new", "small")]),
            response("第一份文件已读"),
            response("已完成"),
        ],
        threshold=1450,
        agent=True,
    )
    (tmp_path / "large").write_text("x" * 3300)
    (tmp_path / "small").write_text("y" * 2000)
    app._send_message("依次检查两份文件")
    assert app.conversation.compaction_count == 1
    history = json.loads(requests[2]["messages"][-1]["content"])["history"]
    assert history[-1]["tool_call_id"] == "old"
    final = requests[-1]["messages"]
    assert final[-3]["content"] == "依次检查两份文件"
    assert [call["id"] for call in final[-2]["tool_calls"]] == ["new"]
    assert final[-1]["tool_call_id"] == "new"


def test_large_current_request_never_invokes_model(tmp_path, capsys):
    app, requests = app_with_responses(tmp_path, [])
    app._send_message("大" * 2000)
    assert "threshold" in capsys.readouterr().out
    assert requests == [] and app.conversation.compaction_count == 0


def test_threshold_config_and_legacy_trimming(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test")
    monkeypatch.setenv("LLM_MODEL", "m")
    monkeypatch.delenv("LLM_COMPACTION_THRESHOLD_TOKENS", raising=False)
    assert load_settings(load_dotenv_file=False).compaction_threshold_tokens == 32_000
    monkeypatch.setenv("LLM_COMPACTION_THRESHOLD_TOKENS", "-1")
    with pytest.raises(ConfigError, match="LLM_COMPACTION_THRESHOLD_TOKENS"):
        load_settings(load_dotenv_file=False)
    monkeypatch.setenv("LLM_COMPACTION_THRESHOLD_TOKENS", "0")
    threshold = load_settings(load_dotenv_file=False).compaction_threshold_tokens
    app, requests = app_with_responses(
        tmp_path, [response("one"), response("two")], threshold=threshold
    )
    app._send_message("question 1")
    app._send_message("question 2")
    assert len(requests) == 2 and app.conversation.was_truncated
    assert app.conversation.compaction_count == 0
