"""Terminal UI using Rich.

Handles all display concerns:
- Welcome banner
- Input prompts
- Streaming output
- Status, error, and warning messages
- Safe display (no API key leakage)
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from typing import Callable, Iterator

from rich.console import Console
from rich.live import Live
from rich.markdown import Markdown
from rich.panel import Panel
from rich.spinner import Spinner

from llm_cli.agent_events import (
    AgentCancelled,
    AgentCompleted,
    AgentEvent,
    AgentFailed,
    AgentStarted,
    AgentStopped,
    IterationFailed,
    IterationStarted,
    ModeChanged,
    PermissionRequested,
    PermissionResolved,
    PlanGenerated,
    ResponseStarted,
    TextDelta,
    ToolBatchCompleted,
    ToolBatchStarted,
    ToolCompleted,
    ToolFailed,
    ToolStarted,
)
from llm_cli.commands import HELP_TEXT, format_history, format_status
from llm_cli.config import Settings
from llm_cli.conversation import Conversation
from llm_cli.permissions.models import PermissionResponse
from llm_cli.tool_events import ToolUseComplete
from llm_cli.tools.result import ToolResult

console = Console()


# ---------------------------------------------------------------------------
# Welcome banner
# ---------------------------------------------------------------------------

COMMANDS_HELP_BRIEF = (
    "[bold]Commands:[/bold] "
    "/help  /clear  /history  /status  /system  /retry  /plan  /do  /mcp  /exit\n"
    "Type [bold]/help[/bold] for details."
)


def show_welcome(settings: Settings, *, mcp_summary: str | None = None) -> None:
    """Display the welcome banner on startup."""
    mcp_text = f"MCP:      [dim]{mcp_summary}[/dim]\n\n" if mcp_summary else ""
    console.print()
    console.print(
        Panel.fit(
            f"[bold cyan]LLM Terminal Chat[/bold cyan]\n\n"
            f"Model:    [green]{settings.model}[/green]\n"
            f"Base URL: [dim]{settings.safe_base_url}[/dim]\n\n"
            f"Mode:     [yellow]{settings.agent.default_mode}[/yellow]\n\n"
            f"{mcp_text}"
            f"{COMMANDS_HELP_BRIEF}",
            border_style="cyan",
        )
    )
    console.print()


# ---------------------------------------------------------------------------
# Input
# ---------------------------------------------------------------------------


def prompt_user() -> str:
    """Display the input prompt and read a line from the user.

    Returns the raw input string, or empty string on EOF.
    """
    try:
        return console.input("[bold green]You >[/bold green] ")
    except EOFError:
        return ""
    except KeyboardInterrupt:
        console.print()
        return ""


# ---------------------------------------------------------------------------
# Streaming output
# ---------------------------------------------------------------------------


@contextmanager
def streaming_output() -> Iterator[Callable[[str], None]]:
    """Context manager for streaming assistant output.

    Yields a callback that accepts text chunks and renders them live.

    Usage:
        with streaming_output() as on_chunk:
            on_chunk("Hello")
            on_chunk(" world!")
        # Final newline is printed on exit.
    """
    accumulated: list[str] = []

    spinner = Spinner("dots", text="[dim]Waiting for response...[/dim]")
    with Live(spinner, console=console, refresh_per_second=10, transient=False) as live:
        first_chunk = True

        class StreamController:
            def __call__(self, text: str) -> None:
                nonlocal first_chunk
                if first_chunk:
                    first_chunk = False
                    # Switch from spinner to markdown render
                accumulated.append(text)
                md = Markdown("".join(accumulated))
                live.update(md)

            @contextmanager
            def pause(self) -> Iterator[None]:
                live.stop()
                try:
                    yield
                finally:
                    live.start()

        try:
            yield StreamController()
        except Exception:
            # Stream was interrupted — show what we have
            if accumulated:
                live.update(
                    Markdown(
                        "".join(accumulated)
                        + "\n\n[bold red]⚠ Response incomplete (stream interrupted)[/bold red]"
                    )
                )
            raise
        finally:
            pass

    # Newline after stream ends
    console.print()


# ---------------------------------------------------------------------------
# Status messages
# ---------------------------------------------------------------------------


def show_info(text: str) -> None:
    """Display an informational message."""
    console.print(f"[dim]{text}[/dim]")


def show_success(text: str) -> None:
    """Display a success message."""
    console.print(f"[green]{text}[/green]")


def show_warning(text: str) -> None:
    """Display a warning message."""
    console.print(f"[yellow]⚠ {text}[/yellow]")


def show_error(text: str) -> None:
    """Display an error message."""
    console.print(f"[bold red]✗ {text}[/bold red]")


def show_debug(text: str) -> None:
    """Display a debug-level message (only in debug mode)."""
    console.print(f"[dim italic]{text}[/dim italic]")


# ---------------------------------------------------------------------------
# Command outputs
# ---------------------------------------------------------------------------


def display_help() -> None:
    """Show the full help text."""
    console.print(Panel.fit(HELP_TEXT, title="Help", border_style="blue"))


def display_status(settings: Settings, conversation: Conversation) -> None:
    """Show safe status information."""
    text = format_status(settings, conversation)
    console.print(Panel.fit(text, title="Status", border_style="blue"))


def display_mcp_status(text: str) -> None:
    """Show MCP status without env/header values."""
    console.print(Panel.fit(text, title="MCP", border_style="blue"))


def display_history(conversation: Conversation) -> None:
    """Show conversation history."""
    text = format_history(conversation)
    console.print(Panel.fit(text, title="History", border_style="blue"))


def display_unknown_command(cmd: str) -> None:
    """Show an unknown command warning."""
    show_warning(f"Unknown command: {cmd}. Type /help for available commands.")


def display_system_usage() -> None:
    """Show usage hint for /system command."""
    show_info("Usage: /system <text> — sets the system prompt and clears history.")


# ---------------------------------------------------------------------------
# Tool status display
# ---------------------------------------------------------------------------


def display_tool_start(call: ToolUseComplete) -> None:
    """Display a tool execution start state."""
    # Keep successful tool calls quiet; failures are shown by display_tool_result().
    _ = call


def display_tool_result(call: ToolUseComplete, result: ToolResult) -> None:
    """Display only the tool output on success, and concise errors on failure."""
    _ = call
    if result.success:
        if result.output:
            console.print(result.output, markup=False)
        return

    if result.error:
        show_error(result.error)
    if result.output:
        console.print(result.output, markup=False)


def display_agent_event(
    event: AgentEvent,
    *,
    on_text_delta: Callable[[str], None] | None = None,
) -> None:
    """Render one AgentEvent without owning Agent control flow."""
    if isinstance(event, TextDelta):
        if on_text_delta:
            on_text_delta(event.text)
        else:
            console.print(event.text, end="", markup=False)
        return
    if isinstance(event, AgentStarted):
        show_info(f"Agent started ({_mode_label(event.mode)}).")
        return
    if isinstance(event, IterationStarted):
        show_info(f"Iteration {event.iteration}.")
        return
    if isinstance(event, IterationFailed):
        prefix = "Retryable" if event.retryable else "Non-retryable"
        show_warning(f"{prefix} iteration {event.iteration} error: {event.message}")
        return
    if isinstance(event, ResponseStarted):
        return
    if isinstance(event, ToolBatchStarted):
        show_info(
            f"Tool batch {event.batch_index}: {event.concurrency}, {event.call_count} call(s)."
        )
        return
    if isinstance(event, ToolStarted):
        show_info(f"Tool start: {event.tool_name} ({event.call_id}).")
        return
    if isinstance(event, ToolCompleted):
        show_info(f"Tool done: {event.tool_name} ({event.call_id}).")
        return
    if isinstance(event, ToolFailed):
        show_warning(f"Tool failed: {event.tool_name} ({event.call_id}) {event.result_summary}")
        return
    if isinstance(event, ToolBatchCompleted):
        show_info(f"Tool batch {event.batch_index} completed.")
        return
    if isinstance(event, PlanGenerated):
        show_info("Plan generated.")
        return
    if isinstance(event, PermissionRequested):
        show_warning(f"Permission required for {event.tool_name}: {event.reason}")
        return
    if isinstance(event, PermissionResolved):
        show_info("Permission allowed." if event.allowed else "Permission denied.")
        return
    if isinstance(event, AgentCompleted):
        if event.mode == "plan":
            show_success("Plan complete.")
        return
    if isinstance(event, AgentStopped):
        show_warning(f"Agent stopped: {event.stop_reason}.")
        return
    if isinstance(event, AgentCancelled):
        show_warning("Agent cancelled.")
        return
    if isinstance(event, AgentFailed):
        show_error(event.message)
        return
    if isinstance(event, ModeChanged):
        show_info(f"已切换到 {_mode_label(event.mode)}")


def _mode_label(mode: str) -> str:
    labels = {
        "default": "Default mode",
        "accept_edits": "Accept Edits mode",
        "plan": "Plan mode",
        "bypass_permissions": "YOLO mode — hard safety guards remain enabled",
    }
    return labels.get(mode, mode)


def prompt_permission(
    event: PermissionRequested,
    *,
    input_func: Callable[[str], str] | None = None,
    is_tty: bool | None = None,
) -> PermissionResponse:
    """Ask the user for permission, defaulting to deny on errors."""
    if is_tty is None:
        is_tty = console.is_terminal
    if not is_tty:
        show_warning("Permission request denied: non-interactive terminal.")
        return PermissionResponse(request_id=event.request_id, allowed=False)
    reader = input_func or console.input
    console.print(
        Panel.fit(
            "\n".join(
                [
                    f"Tool: {event.tool_name}",
                    *_format_permission_source(event),
                    f"Summary: {event.summary}",
                    f"Reason: {event.reason}",
                    f"Risk: {event.risk_level}",
                    "",
                    "Preview:",
                    *_format_permission_preview(event),
                    "",
                    "Choose one:",
                    "[ ] 1  Allow once",
                    "[ ] 2  Always allow for this session",
                    "[ ] 3  Deny (default)",
                    "",
                    "[d] Details",
                ]
            ),
            title="Permission",
            border_style="yellow",
        )
    )
    details_shown = False
    while True:
        try:
            answer = reader("Select [1/2/3/d] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            console.print()
            return PermissionResponse(request_id=event.request_id, allowed=False)
        except Exception:
            return PermissionResponse(request_id=event.request_id, allowed=False)
        if answer == "":
            return PermissionResponse(request_id=event.request_id, allowed=False)
        if answer in {"1", "y", "yes", "是", "允许"}:
            return PermissionResponse(request_id=event.request_id, allowed=True)
        if answer in {"2", "a", "always", "始终允许", "本会话允许"}:
            return PermissionResponse(
                request_id=event.request_id,
                allowed=True,
                remember_for_session=True,
            )
        if answer in {"3", "n", "no", "否", "拒绝"}:
            return PermissionResponse(request_id=event.request_id, allowed=False)
        if answer in {"d", "detail", "details", "详情"}:
            if details_shown:
                show_info("Details are already shown above. Select 1, 2, or 3.")
                continue
            console.print(
                Panel.fit(
                    "\n".join(_format_permission_preview(event)),
                    title="Details",
                    border_style="dim",
                )
            )
            details_shown = True
            continue
        show_warning("Enter 1, 2, 3, or d.")


def _format_permission_preview(event: PermissionRequested) -> list[str]:
    arguments = event.arguments_redacted
    if not arguments:
        return [f"  {event.arguments_preview}"]
    rendered: list[str] = []
    for key in (
        "path",
        "root",
        "cwd",
        "command",
        "pattern",
        "query",
        "old_text",
        "new_text",
        "content",
    ):
        if key not in arguments:
            continue
        value = _preview_value(arguments[key])
        label = key.replace("_", " ").title()
        rendered.append(f"  {label}: {value}")
    for key in sorted(arguments):
        if key in {
            "path",
            "root",
            "cwd",
            "command",
            "pattern",
            "query",
            "old_text",
            "new_text",
            "content",
        }:
            continue
        rendered.append(f"  {key}: {_preview_value(arguments[key])}")
    return rendered or [f"  {event.arguments_preview}"]


def _format_permission_source(event: PermissionRequested) -> list[str]:
    if event.source != "mcp":
        return []
    lines = ["Source: MCP"]
    if event.source_name:
        lines.append(f"Server: {event.source_name}")
    if event.remote_tool_name:
        lines.append(f"Remote tool: {event.remote_tool_name}")
    return lines


def _preview_value(value: object, *, max_chars: int = 180) -> str:
    if isinstance(value, str):
        text = value
    else:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    text = text.replace("\n", "\\n")
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 3] + "..."


def _summarize(value: object, *, max_chars: int = 160) -> str:
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    text = value.replace("\n", "\\n")
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 3] + "..."
