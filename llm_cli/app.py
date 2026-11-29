"""Main REPL application loop.

Orchestrates configuration, conversation state, the API client,
command execution, and the terminal UI.
"""

from __future__ import annotations

from contextlib import nullcontext

from llm_cli.agent import Agent
from llm_cli.agent_events import PermissionRequested
from llm_cli.client import LLMClient
from llm_cli.commands import ActionKind, ActionResult, parse_input
from llm_cli.compaction import CompactionError, prepare_messages
from llm_cli.config import ConfigError, Settings, load_settings
from llm_cli.conversation import Conversation
from llm_cli.errors import (
    APIRequestError,
    AuthenticationError,
    LLMCLIError,
    NetworkError,
    ProtocolError,
    RateLimitError,
    ServerError,
    StreamInterruptedError,
    TimeoutError,
)
from llm_cli.mcp.config_loader import load_mcp_server_configs
from llm_cli.mcp.errors import MCPError
from llm_cli.mcp.manager import MCPManager, MCPManagerSummary
from llm_cli.permissions.checker import PermissionChecker
from llm_cli.permissions.loader import load_permission_rules
from llm_cli.permissions.models import PermissionMode
from llm_cli.permissions.rules import PermissionRuleError
from llm_cli.prompt import build_environment_context
from llm_cli.tool_messages import build_tool_result_message
from llm_cli.tool_runner import execute_tool_calls_serially
from llm_cli.tools.errors import ToolErrorCode
from llm_cli.tools.registry import ToolRegistry, create_default_registry
from llm_cli.tools.result import ToolResult
from llm_cli.tools.validation import error_metadata
from llm_cli.ui import (
    console,
    display_agent_event,
    display_help,
    display_history,
    display_mcp_status,
    display_status,
    display_system_usage,
    display_tool_result,
    display_tool_start,
    display_unknown_command,
    prompt_permission,
    show_error,
    show_info,
    show_success,
    show_warning,
    show_welcome,
    streaming_output,
)


class App:
    """Main application that runs the REPL loop."""

    def __init__(self) -> None:
        self.settings: Settings | None = None
        self.conversation: Conversation | None = None
        self.client: LLMClient | None = None
        self.tool_registry: ToolRegistry | None = None
        self.mcp_manager: MCPManager | None = None
        self.mcp_summary: MCPManagerSummary | None = None
        self.agent: Agent | None = None
        self.permission_checker: PermissionChecker | None = None
        self._running = False

    # ------------------------------------------------------------------
    # Startup
    # ------------------------------------------------------------------

    def run(self) -> int:
        """Entry point. Returns exit code (0 for success, 1 for error)."""
        # Load configuration
        try:
            self.settings = load_settings()
        except ConfigError as exc:
            show_error(str(exc))
            return 1
        except (ValueError, TypeError) as exc:
            show_error(f"Invalid configuration: {exc}")
            return 1

        # Initialize conversation
        self.conversation = Conversation(
            system_prompt=self.settings.system_prompt,
            _max_context=self.settings.max_context_messages,
            compaction_threshold_tokens=self.settings.compaction_threshold_tokens,
        )

        # Initialize API client
        self.client = LLMClient(self.settings)

        self.tool_registry = (
            create_default_registry(
                self.settings.resolved_workspace_root,
                max_output_chars=self.settings.tool_max_output_chars,
                bash_timeout_seconds=self.settings.tool_bash_timeout_seconds,
                disabled_tools=list(self.settings.disabled_tools),
            )
            if self.settings.tools_enabled
            else ToolRegistry()
        )
        try:
            mcp_configs = load_mcp_server_configs(self.settings.resolved_workspace_root)
            self.mcp_manager = MCPManager(configs=mcp_configs, registry=self.tool_registry)
            self.mcp_summary = self.mcp_manager.connect_all()
        except MCPError as exc:
            show_error(str(exc))
            if self.mcp_manager is not None:
                self.mcp_manager.close_all()
            return 1
        if self.mcp_summary is not None:
            for warning in self.mcp_summary.warnings:
                show_warning(f"MCP warning: {warning}")
        try:
            rules = load_permission_rules(
                self.settings.resolved_permission_rule_paths,
                known_tools={tool.name for tool in self.tool_registry.list_all()},
            )
        except PermissionRuleError as exc:
            show_error(str(exc))
            if self.mcp_manager is not None:
                self.mcp_manager.close_all()
            return 1
        self.permission_checker = PermissionChecker(
            registry=self.tool_registry,
            workspace_root=str(self.settings.resolved_workspace_root),
            mode=PermissionMode(self.settings.agent.default_mode),
            rules=rules,
        )
        self.agent = Agent(
            client=self.client,
            registry=self.tool_registry,
            config=self.settings.agent,
            conversation=self.conversation,
            permission_checker=self.permission_checker,
        )

        # Setup signal handling for graceful Ctrl+C
        self._setup_signals()

        # Show welcome
        show_welcome(self.settings, mcp_summary=self._mcp_welcome_summary())

        # Enter REPL
        self._running = True
        try:
            self._repl()
        except KeyboardInterrupt:
            console.print()
        finally:
            if self.mcp_manager is not None:
                self.mcp_manager.close_all()
            if self.client is not None:
                pass  # httpx.Client is created per-request via context manager
            console.print("[dim]Goodbye![/dim]")

        return 0

    # ------------------------------------------------------------------
    # Signal handling
    # ------------------------------------------------------------------

    def _setup_signals(self) -> None:
        """Configure signal handlers for graceful interrupt/exit."""
        # Let Python's default KeyboardInterrupt handling work for SIGINT.
        # We handle KeyboardInterrupt explicitly in the REPL loop.
        pass

    # ------------------------------------------------------------------
    # REPL
    # ------------------------------------------------------------------

    def _repl(self) -> None:
        """Run the read-eval-print loop."""
        while self._running:
            try:
                user_input = console.input("[bold green]You >[/bold green] ")
            except EOFError:
                # Ctrl+D
                console.print()
                break
            except KeyboardInterrupt:
                # Ctrl+C on input line
                console.print()
                console.print("[dim]Press Ctrl+C again to exit, or type /exit.[/dim]")
                continue

            if not user_input:
                # Graceful handling of empty input from Ctrl+D on empty line
                if user_input == "":
                    # Check if this was really EOF (empty input on EOFError already
                    # handled above). Empty line from user is fine — just skip.
                    pass
                continue

            # Parse and dispatch
            result = parse_input(user_input)
            self._dispatch(result)

    def _dispatch(self, result: ActionResult) -> None:
        """Execute the action returned by the command parser."""
        kind = result.kind

        if kind == ActionKind.NOOP:
            return

        if kind == ActionKind.EXIT:
            self._running = False
            return

        if kind == ActionKind.HELP:
            display_help()
            return

        if kind == ActionKind.CLEAR:
            assert self.conversation is not None
            self.conversation.clear()
            show_success("Conversation cleared. System prompt preserved.")
            return

        if kind == ActionKind.HISTORY:
            assert self.conversation is not None
            display_history(self.conversation)
            return

        if kind == ActionKind.STATUS:
            assert self.settings is not None
            assert self.conversation is not None
            display_status(self.settings, self.conversation)
            return

        if kind == ActionKind.MCP:
            if self.mcp_manager is None:
                display_mcp_status("No MCP servers configured.")
                return
            display_mcp_status(self.mcp_manager.format_status())
            return

        if kind == ActionKind.SYSTEM:
            if not result.text:
                display_system_usage()
                return
            assert self.conversation is not None
            self.conversation.set_system_prompt(result.text)
            show_success("System prompt updated. Conversation cleared.")
            show_info(f"New system prompt: {result.text}")
            return

        if kind == ActionKind.PLAN:
            assert self.agent is not None
            display_agent_event(self.agent.set_mode("plan"))
            return

        if kind == ActionKind.DO:
            assert self.agent is not None
            display_agent_event(self.agent.set_mode("accept_edits"))
            return

        if kind == ActionKind.MODE:
            assert self.agent is not None
            if not result.text:
                show_info(f"Current permission mode: {self.agent.mode}")
                show_info("Modes: default, accept_edits, plan, bypass_permissions (yolo).")
                return
            try:
                event = self.agent.set_mode(result.text)  # type: ignore[arg-type]
            except ValueError as exc:
                show_error(str(exc))
                return
            display_agent_event(event)
            if event.mode == "bypass_permissions":
                show_warning(
                    "YOLO bypasses ordinary permission prompts, but dangerous commands, "
                    "path sandboxing, and sensitive file protection remain enabled."
                )
            return

        if kind == ActionKind.RETRY:
            assert self.conversation is not None
            last_input = self.conversation.last_user_input
            if last_input is None:
                show_warning("Nothing to retry. Type a message first.")
                return
            show_info(f"Retrying: {last_input}")
            self._send_message(last_input, resume=self.conversation.retry_pending)
            return

        if kind == ActionKind.UNKNOWN:
            display_unknown_command(result.text)
            return

        if kind == ActionKind.MESSAGE:
            self._send_message(result.text)
            return

    # ------------------------------------------------------------------
    # Message sending
    # ------------------------------------------------------------------

    def _send_message(self, text: str, *, resume: bool = False) -> None:
        """Send a user message to the LLM and handle the response."""
        assert self.conversation is not None
        assert self.client is not None
        assert self.settings is not None
        if (
            self.agent is not None
            and self.settings.agent.enabled
            and hasattr(self.client, "stream_chat_events")
        ):
            try:
                with streaming_output() as on_chunk:
                    self._drive_agent_run(text, on_chunk, resume=resume)
            except KeyboardInterrupt:
                console.print()
                show_warning("Request cancelled.")
            return

        # Add user message to history BEFORE the request
        if not resume:
            self.conversation.add_user_message(text)

        try:
            environment = build_environment_context(self.settings.resolved_workspace_root)
            tools = self.tool_registry.to_api_tools() if self.tool_registry is not None else []
            messages = prepare_messages(
                self.conversation, self.client, tools=tools, environment=environment
            )
            self.conversation.retry_pending = False
            # Send request with streaming
            with streaming_output() as on_chunk:
                if self.tool_registry is not None:
                    response = self.client.chat_structured(
                        messages,
                        on_status=show_info,
                        on_chunk=None,
                        tool_definitions=tools,
                        system_prompt=self.conversation.system_prompt,
                        environment_context=environment,
                    )
                    full_text = response.text
                    is_complete = response.is_complete
                    if full_text and not response.tool_calls and not response.tool_errors:
                        on_chunk(full_text)
                else:
                    full_text, is_complete = self.client.chat(
                        messages,
                        on_status=show_info,
                        on_chunk=on_chunk,
                        system_prompt=self.conversation.system_prompt,
                        environment_context=environment,
                    )
                    response = None

            if not is_complete:
                show_warning("Response may be incomplete (stream interrupted).")
                # Don't add incomplete response to history
                self.conversation.rollback_last_user()
                return

            # Success — add assistant message to history
            if response is not None and response.tool_errors:
                self._handle_tool_parse_errors(response.tool_errors)

            if response is not None and response.tool_calls:
                assert self.tool_registry is not None
                self.conversation.add_assistant_tool_calls(
                    calls=[
                        {"call_id": call.call_id, "name": call.name, "arguments": call.arguments}
                        for call in response.tool_calls
                    ],
                    text=full_text,
                )
                records = execute_tool_calls_serially(
                    response.tool_calls,
                    self.tool_registry,
                    on_start=display_tool_start,
                    on_finish=display_tool_result,
                )
                self.conversation.add_tool_result_messages(
                    [
                        {
                            "tool_call_id": record.message.tool_call_id,
                            "content": record.message.content,
                            "is_error": record.message.is_error,
                        }
                        for record in records
                    ]
                )
            elif full_text:
                self.conversation.add_assistant_message(full_text)

        except KeyboardInterrupt:
            # User cancelled the request
            console.print()
            show_warning("Request cancelled.")
            self.conversation.rollback_last_user()
            return

        except CompactionError as exc:
            self.conversation.retry_pending = True
            show_error(str(exc))

        except AuthenticationError as exc:
            show_error(str(exc))
            show_info("Check your LLM_API_KEY and try again.")
            self.conversation.rollback_last_user()

        except RateLimitError as exc:
            show_warning(str(exc))
            self.conversation.rollback_last_user()

        except (NetworkError, TimeoutError) as exc:
            show_error(str(exc))
            self.conversation.rollback_last_user()

        except ServerError as exc:
            show_error(str(exc))
            self.conversation.rollback_last_user()

        except APIRequestError as exc:
            show_error(str(exc))
            self.conversation.rollback_last_user()

        except StreamInterruptedError as exc:
            show_warning(f"Stream interrupted: {exc}")
            self.conversation.rollback_last_user()

        except ProtocolError as exc:
            show_error(f"Protocol error: {exc}")
            self.conversation.rollback_last_user()

        except LLMCLIError as exc:
            show_error(f"Unexpected error: {exc}")
            self.conversation.rollback_last_user()

    def _drive_agent_run(self, text: str, on_chunk, *, resume: bool = False) -> None:
        assert self.agent is not None
        events = self.agent.run(text, resume=resume)
        pending_response = None
        while True:
            try:
                event = (
                    events.send(pending_response) if pending_response is not None else next(events)
                )
            except StopIteration:
                return
            pending_response = None
            if isinstance(event, PermissionRequested):
                pause = getattr(on_chunk, "pause", None)
                with pause() if pause is not None else nullcontext():
                    pending_response = prompt_permission(event)
                continue
            display_agent_event(event, on_text_delta=on_chunk)

    def _handle_tool_parse_errors(self, errors) -> None:  # noqa: ANN001
        assert self.conversation is not None
        for error in errors:
            show_error(f"Tool parse error for {error.call_id}: {error.error}")
            result = ToolResult.fail(
                error.name or "tool_use",
                error.error,
                metadata=error_metadata(ToolErrorCode.INVALID_ARGUMENTS),
            )
            message = build_tool_result_message(error.call_id, result)
            self.conversation.add_tool_result_message(
                tool_call_id=message.tool_call_id,
                content=message.content,
                is_error=message.is_error,
            )

    def _mcp_welcome_summary(self) -> str:
        if self.mcp_summary is None:
            return "No MCP servers configured."
        if self.mcp_summary.connected_servers == 0 and self.mcp_summary.registered_tools == 0:
            return "No MCP servers configured."
        return (
            f"Connected to {self.mcp_summary.connected_servers} MCP server(s), "
            f"{self.mcp_summary.registered_tools} tools registered."
        )


def main() -> int:
    """Application entry point."""
    app = App()
    return app.run()
