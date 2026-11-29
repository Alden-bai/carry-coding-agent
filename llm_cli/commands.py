"""Command parsing for the REPL loop.

All commands start with '/'. The parser is a pure function
that returns a structured result; it does not perform I/O.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from llm_cli.config import Settings
    from llm_cli.conversation import Conversation


class ActionKind(Enum):
    """Kinds of action returned by the command parser."""

    MESSAGE = auto()  # Normal message to send to the model
    HELP = auto()  # Display help
    CLEAR = auto()  # Clear conversation history
    HISTORY = auto()  # Show conversation history
    STATUS = auto()  # Show current status
    SYSTEM = auto()  # Update system prompt
    RETRY = auto()  # Retry last user message
    PLAN = auto()  # Switch to read-only planning mode
    DO = auto()  # Switch to Accept Edits mode
    MODE = auto()  # View or switch permission mode
    MCP = auto()  # Show MCP server/tool status
    EXIT = auto()  # Exit the program
    NOOP = auto()  # Do nothing (empty input)
    UNKNOWN = auto()  # Unknown slash command


@dataclass(frozen=True)
class ActionResult:
    """Result of parsing a line of user input."""

    kind: ActionKind
    text: str = ""  # Message text, system prompt argument, or display text


# ---------------------------------------------------------------------------
# Known commands and their action kinds
# ---------------------------------------------------------------------------

_COMMANDS: dict[str, ActionKind] = {
    "/help": ActionKind.HELP,
    "/clear": ActionKind.CLEAR,
    "/history": ActionKind.HISTORY,
    "/status": ActionKind.STATUS,
    "/retry": ActionKind.RETRY,
    "/plan": ActionKind.PLAN,
    "/do": ActionKind.DO,
    "/exit": ActionKind.EXIT,
    "/quit": ActionKind.EXIT,
}


def parse_input(user_input: str) -> ActionResult:
    """Parse one line of user input into a structured action.

    Returns:
        ActionResult with the appropriate kind and any associated text.
    """
    stripped = user_input.strip()

    # Empty input → no-op
    if not stripped:
        return ActionResult(kind=ActionKind.NOOP)

    # Not a command → regular message
    if not stripped.startswith("/"):
        return ActionResult(kind=ActionKind.MESSAGE, text=stripped)

    # Split into command and argument
    parts = stripped.split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1] if len(parts) > 1 else ""

    # Exact-match commands
    if cmd in _COMMANDS:
        kind = _COMMANDS[cmd]
        if kind == ActionKind.SYSTEM:
            return ActionResult(kind=ActionKind.SYSTEM, text=arg)
        return ActionResult(kind=kind)

    # /system with arg
    if cmd == "/system":
        return ActionResult(kind=ActionKind.SYSTEM, text=arg)

    if cmd == "/mode":
        return ActionResult(kind=ActionKind.MODE, text=_normalize_mode_arg(arg))

    if cmd == "/mcp":
        return ActionResult(kind=ActionKind.MCP, text=arg)

    # Unknown command
    return ActionResult(kind=ActionKind.UNKNOWN, text=cmd)


# ---------------------------------------------------------------------------
# Help text
# ---------------------------------------------------------------------------

HELP_TEXT = """Available commands:
  /help          Show this help message
  /clear         Clear conversation history (keeps system prompt)
  /history       Show conversation history summary
  /status        Show current settings and session status
  /system <text> Set a new system prompt (clears conversation)
  /retry         Resend the last user message
  /plan          Switch to read-only planning mode
  /do            Switch to Accept Edits mode
  /mode [mode]   View or switch mode: default, accept-edits, plan, yolo
  /mcp           Show MCP server and tool status
  Permission: Default reads automatically and asks for edits/Bash.
              Accept Edits allows file edits and asks for Bash.
              Plan is read-only. YOLO skips confirmations but keeps hard guards.
  /exit, /quit   Exit the program

Tips:
  - Press Ctrl+C to cancel the current input or request.
  - Press Ctrl+D to exit.
  - Empty lines are ignored."""

# ---------------------------------------------------------------------------
# Display helpers (pure functions, no I/O)
# ---------------------------------------------------------------------------


def format_status(settings: "Settings", conversation: "Conversation") -> str:
    """Build a safe status string (no API key exposure)."""
    truncated = " (truncated)" if conversation.was_truncated else ""
    threshold = conversation.compaction_threshold_tokens
    context_limit = (
        f"{threshold} estimated tokens"
        if threshold
        else f"{settings.max_context_messages} messages"
    )
    return (
        f"Model:        {settings.model}\n"
        f"Base URL:     {settings.safe_base_url}\n"
        f"Temperature:  {settings.temperature}\n"
        f"Timeout:      {settings.timeout_seconds}s\n"
        f"Max retries:  {settings.max_retries}\n"
        f"Max context:  {context_limit}\n"
        f"Compactions:  {conversation.compaction_count}\n"
        f"Permission:   {settings.agent.default_mode}\n"
        f"Messages:     {conversation.message_count} total "
        f"({conversation.user_assistant_count} user/assistant){truncated}"
    )


def format_history(conversation: "Conversation") -> str:
    """Build a readable history summary."""
    lines: list[str] = []
    for i, msg in enumerate(conversation.messages):
        role_label = {"system": "SYSTEM", "user": "YOU", "assistant": "AI"}.get(
            msg.role, msg.role.upper()
        )
        content = _summarize_content(msg.content)
        # Truncate long messages for display
        if len(content) > 120:
            content = content[:117] + "..."
        lines.append(f"  [{i}] {role_label}: {content}")
    if not lines:
        return "  (no history)"
    return "\n".join(lines)


def format_history_brief(conversation: "Conversation") -> str:
    """A compact history view showing just the role sequence."""
    roles = [m.role for m in conversation.messages]
    return f"History ({len(roles)} messages): {' → '.join(roles)}"


def _summarize_content(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if not isinstance(block, dict):
                continue
            block_type = block.get("type")
            if block_type == "text":
                parts.append(str(block.get("text", "")))
            elif block_type == "tool_use":
                parts.append(f"[tool_use {block.get('name')} {block.get('id')}]")
            elif block_type == "tool_result":
                state = "error" if block.get("is_error") else "ok"
                parts.append(f"[tool_result {block.get('tool_call_id')} {state}]")
        return " ".join(parts)
    return str(content)


def _normalize_mode_arg(value: str) -> str:
    normalized = value.strip().lower().replace("-", "_")
    aliases = {
        "accept_edits": "accept_edits",
        "accept": "accept_edits",
        "edits": "accept_edits",
        "bypass_permissions": "bypass_permissions",
        "bypass": "bypass_permissions",
        "yolo": "bypass_permissions",
        "guarded": "default",
        "normal": "accept_edits",
        "trusted": "bypass_permissions",
        "locked": "plan",
    }
    if not normalized:
        return ""
    return aliases.get(normalized, normalized)
