# Changelog

## 0.5.0

- Added MCP JSON-RPC 2.0 models, strict codec validation, and safe protocol errors.
- Added stdio and Streamable HTTP MCP transports with isolated stdio environment handling, HTTP status mapping, response limits, session ID reuse, and unsupported SSE detection.
- Added MCP Client lifecycle management for initialize, initialized notifications, tool discovery, request/response matching, notifications, timeouts, and tool calls.
- Added a dedicated background asyncio runtime and `MCPToolWrapper` so synchronous Agent tools can call async MCP clients without nested `asyncio.run()`.
- Added MCPManager for three-layer YAML config loading, server connection caching, dynamic ToolRegistry registration, optional/required failure semantics, rollback, and close/unregister lifecycle.
- Integrated MCP tools with permission modes, HITL metadata, App startup/shutdown, `/mcp` status, README docs, config examples, and mock-only automated tests.
- Current MCP non-goals remain Resources, Prompts, Sampling, Elicitation, OAuth, automatic server installation, persistent SSE UI, and MCP server sandboxing.

## 0.4.0

- Reworked local-tool permissions into four public modes: `default`, `accept_edits`, `plan`, and `bypass_permissions`/YOLO.
- Changed the default local-tool mode to `default`: read/search tools run automatically, while file edits and Bash ask for confirmation.
- Added session-scoped "always allow" HITL rules that stay in memory and are scoped to the same tool/path or tool/Bash command.
- Hardened non-bypassable safety checks for dangerous Bash commands, workspace path escapes, symlink escapes, sensitive credential files, and output redaction.
- Kept legacy mode aliases: `guarded -> default`, `normal -> accept_edits`, `trusted -> bypass_permissions`, and `locked -> plan`; conflicting new/legacy env vars fail startup.

## 0.3.0

- Added the ReAct Agent loop with structured `AgentEvent` output.
- Added bounded safe-tool concurrency and strict serial execution for write/edit/bash tools.
- Added `/plan` read-only planning mode and `/do` normal execution mode.
- Added code-level Plan Mode tool filtering and `tool_not_allowed_in_mode` results.
- Added Agent loop, stream collector, tool batching, and Plan Mode tests.

## 0.2.0

- Added local tool calling foundation and tool result message handling.
