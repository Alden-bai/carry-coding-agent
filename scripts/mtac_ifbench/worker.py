"""Run one turn with the project's actual Agent inside the task sandbox."""

import json
import sys
from dataclasses import asdict
from pathlib import Path

from llm_cli.agent import Agent
from llm_cli.agent_config import AgentConfig
from llm_cli.agent_events import (
    AgentCancelled,
    AgentCompleted,
    AgentFailed,
    AgentStopped,
    IterationFailed,
)
from llm_cli.client import LLMClient
from llm_cli.config import Settings
from llm_cli.conversation import Conversation, Message
from llm_cli.permissions.checker import PermissionChecker
from llm_cli.permissions.models import PermissionMode
from llm_cli.tools.registry import create_default_registry


class RecordedConversation(Conversation):
    """Capture newly appended messages before either production policy can drop them."""

    def _trim_if_needed(self):
        message = asdict(self.messages[-1])
        for item in message["content"] if isinstance(message["content"], list) else []:
            if item["type"] == "tool_use":
                item["input"] = item.pop("arguments")
            if item["type"] == "tool_result":
                item["tool_use_id"] = item.pop("tool_call_id")
        self.trace.append({"type": message["role"], "message": message})
        super()._trim_if_needed()


def run_turn(request, client_factory=LLMClient):
    root = Path.cwd()
    settings = Settings(
        api_key=request.pop("api_key"),
        model=request["model"],
        base_url=request["base_url"],
        workspace_root=str(root),
    )
    config = AgentConfig(default_mode="bypass_permissions")
    history = RecordedConversation(
        system_prompt=settings.system_prompt,
        _max_context=40,
        compaction_threshold_tokens=request["threshold"],
    )
    history.trace = []
    previous = request.get("state")
    if previous:
        history._messages = [Message(**m) for m in previous["messages"]]
        history._truncated = previous["truncated"]
        history.compaction_count = previous["summaries"]
    registry = create_default_registry(
        root,
        max_output_chars=settings.tool_max_output_chars,
        bash_timeout_seconds=settings.tool_bash_timeout_seconds,
    )
    permissions = PermissionChecker(
        registry=registry, workspace_root=str(root), mode=PermissionMode(config.default_mode)
    )
    agent = Agent(
        client=client_factory(settings),
        registry=registry,
        config=config,
        conversation=history,
        permission_checker=permissions,
    )
    stop = None
    error = ""
    final = ""
    for event in agent.run(request["prompt"]):
        if isinstance(event, AgentCompleted):
            stop, final = event.stop_reason, event.final_text
        elif isinstance(event, IterationFailed):
            error = event.message
        elif isinstance(event, (AgentFailed, AgentCancelled, AgentStopped)):
            stop = event.stop_reason
            error = getattr(event, "message", error)
    if stop is None or stop == "cancelled":
        raise RuntimeError("interrupted turn")
    # Preserve agent-level failures as task outcomes. Retry service/transport outages.
    service_errors = (
        "network",
        "connection",
        "timed out",
        "timeout",
        "authentication",
        "rate limit",
        "server error",
        "unauthorized",
        "insufficient balance",
    )
    if stop != "completed" and any(s in error.lower() for s in service_errors):
        raise RuntimeError("model service failure: " + error)
    return {
        "state": {
            "messages": [asdict(m) for m in history.messages],
            "truncated": history.was_truncated,
            "summaries": history.compaction_count,
        },
        "trace": history.trace,
        "final": final,
        "stop": stop,
    }


if __name__ == "__main__":
    path = Path(sys.argv[1])
    request = json.loads(path.read_text())
    path.unlink()
    result = run_turn(request)
    Path(sys.argv[2]).write_text(json.dumps(result, ensure_ascii=False))
