"""Bash tool with timeout and output limits."""

from __future__ import annotations

import subprocess
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from llm_cli.tools.base import BaseTool
from llm_cli.tools.common import truncate_text
from llm_cli.tools.errors import ToolErrorCode, ToolValidationError
from llm_cli.tools.paths import WorkspacePathResolver
from llm_cli.tools.result import ToolResult
from llm_cli.tools.validation import error_metadata


@dataclass(frozen=True, slots=True)
class CommandResult:
    stdout: str
    stderr: str
    exit_code: int
    duration_ms: int
    timed_out: bool = False


CommandExecutor = Callable[[str, Path, float], CommandResult]


class BashTool(BaseTool):
    name = "bash"
    path_arguments = ("cwd",)
    executes_commands = True
    default_risk = "high"
    description = """在工作区内执行一条 shell 命令，并带有超时和输出限制。

用途：运行测试、lint、format 检查、构建或必要的项目命令。
适用场景：需要验证结果，或需要执行只能通过 shell 完成的操作。
不适用场景：搜索文件或内容时不要使用，应使用 glob 或 grep；读写改文件时不要使用，
应使用 read_file、write_file 或 edit_file。
参数要点：command 必填；cwd 必须保持在工作区内；timeout_seconds 应匹配命令预期耗时。
优先级：先用 glob/grep 定位，用 read_file 检查，用 edit_file/write_file 修改，最后用
bash 验证。
配合关系：作为文件工具修改后的验证步骤。
失败处理：读取错误输出，缩小命令范围，修复最小相关问题，再重新运行对应检查。
重要边界：不得绕过工作区或安全限制，并会拒绝基础危险命令。"""
    input_schema = {
        "type": "object",
        "properties": {
            "command": {"type": "string"},
            "cwd": {"type": "string"},
            "timeout_seconds": {
                "type": "number",
                "minimum": 0.1,
                "maximum": 120,
                "default": 30,
            },
        },
        "required": ["command"],
        "additionalProperties": False,
    }

    def __init__(
        self,
        workspace_root: str | Path,
        *,
        default_timeout_seconds: float = 30,
        max_output_chars: int = 20_000,
        executor: CommandExecutor | None = None,
    ) -> None:
        self._resolver = WorkspacePathResolver(workspace_root)
        self._default_timeout_seconds = default_timeout_seconds
        self._max_output_chars = max_output_chars
        self._executor = executor or _run_subprocess

    def _execute(self, arguments: Mapping[str, Any]) -> ToolResult:
        command = str(arguments["command"])
        if not command.strip():
            return ToolResult.fail(
                self.name,
                "command must not be empty.",
                metadata=error_metadata(ToolErrorCode.INVALID_ARGUMENTS),
            )
        timeout = float(arguments.get("timeout_seconds", self._default_timeout_seconds))
        cwd_arg = str(arguments.get("cwd", "."))
        try:
            cwd = self._resolver.resolve_existing(cwd_arg)
        except ToolValidationError as exc:
            return ToolResult.fail(self.name, str(exc), metadata=error_metadata(exc.code))
        if not cwd.is_dir():
            return ToolResult.fail(
                self.name,
                f"cwd is not a directory: {cwd_arg}",
                metadata=error_metadata(ToolErrorCode.INVALID_ARGUMENTS),
            )

        try:
            completed = self._executor(command, cwd, timeout)
        except Exception as exc:
            return ToolResult.fail(
                self.name,
                f"Command execution failed: {type(exc).__name__}",
                metadata=error_metadata(ToolErrorCode.INTERNAL_ERROR),
            )

        output = _format_command_output(completed.stdout, completed.stderr)
        truncated = truncate_text(output, self._max_output_chars)
        metadata = {
            "cwd": self._resolver.relative(cwd),
            "stdout_chars": len(completed.stdout),
            "stderr_chars": len(completed.stderr),
            "original_output_chars": truncated.original_length,
        }
        if truncated.truncated:
            metadata.update(error_metadata(ToolErrorCode.OUTPUT_TRUNCATED))

        if completed.timed_out:
            return ToolResult.fail(
                self.name,
                f"Command timed out after {timeout:g} seconds.",
                output=truncated.text,
                exit_code=completed.exit_code,
                duration_ms=completed.duration_ms,
                truncated=truncated.truncated,
                metadata={**metadata, "error_code": ToolErrorCode.COMMAND_TIMEOUT.value},
            )
        if completed.exit_code != 0:
            return ToolResult.fail(
                self.name,
                f"Command exited with code {completed.exit_code}.",
                output=truncated.text,
                exit_code=completed.exit_code,
                duration_ms=completed.duration_ms,
                truncated=truncated.truncated,
                metadata={**metadata, "error_code": ToolErrorCode.COMMAND_FAILED.value},
            )
        return ToolResult.ok(
            self.name,
            truncated.text,
            exit_code=completed.exit_code,
            duration_ms=completed.duration_ms,
            truncated=truncated.truncated,
            metadata=metadata,
        )


def _run_subprocess(command: str, cwd: Path, timeout: float) -> CommandResult:
    start = time.monotonic()
    try:
        proc = subprocess.run(
            command,
            cwd=cwd,
            shell=True,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        return CommandResult(
            stdout=proc.stdout,
            stderr=proc.stderr,
            exit_code=proc.returncode,
            duration_ms=int((time.monotonic() - start) * 1000),
        )
    except subprocess.TimeoutExpired as exc:
        return CommandResult(
            stdout=exc.stdout or "",
            stderr=exc.stderr or "",
            exit_code=-1,
            duration_ms=int((time.monotonic() - start) * 1000),
            timed_out=True,
        )


def _format_command_output(stdout: str, stderr: str) -> str:
    parts: list[str] = []
    if stdout:
        parts.append(f"stdout:\n{stdout}")
    if stderr:
        parts.append(f"stderr:\n{stderr}")
    return "\n".join(parts)
