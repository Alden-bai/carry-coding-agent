"""ReadFile tool."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from llm_cli.tools.base import BaseTool
from llm_cli.tools.common import is_probably_binary, truncate_text
from llm_cli.tools.errors import ToolErrorCode, ToolValidationError
from llm_cli.tools.paths import WorkspacePathResolver
from llm_cli.tools.result import ToolResult
from llm_cli.tools.validation import error_metadata


class ReadFileTool(BaseTool):
    name = "read_file"
    description = """读取工作区内的 UTF-8 文本文件。

用途：在已知路径后检查文件内容。
适用场景：回答前读取上下文、修改前检查代码，或从大文件中读取受限行号范围。
不适用场景：路径未知时不要直接使用，应先用 glob；内容位置未知时应先用 grep。
参数要点：path 必填；大文件应使用 start_line/end_line；需要引用行号时启用
show_line_numbers。
优先级：文件发现先用 glob，内容发现先用 grep，随后用 read_file 读取确切内容。
配合关系：配合 glob 找候选路径，配合 grep 找相关行，读取当前内容后再使用 edit_file。
失败处理：用 glob 验证路径，用 grep 缩小搜索范围，或调整行号范围。
重要边界：只读取工作区内文本文件，并且应在任何 edit_file 调用前使用。"""
    concurrency = "safe"
    allowed_modes = frozenset({"normal", "plan"})
    path_arguments = ("path",)
    default_risk = "low"
    input_schema = {
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "start_line": {"type": "integer", "minimum": 1},
            "end_line": {"type": "integer", "minimum": 1},
            "show_line_numbers": {"type": "boolean", "default": False},
        },
        "required": ["path"],
        "additionalProperties": False,
    }

    def __init__(self, workspace_root: str | Path, *, max_output_chars: int = 20_000) -> None:
        self._resolver = WorkspacePathResolver(workspace_root)
        self._max_output_chars = max_output_chars

    def _execute(self, arguments: Mapping[str, Any]) -> ToolResult:
        path_arg = str(arguments["path"])
        try:
            path = self._resolver.resolve_existing(path_arg)
        except ToolValidationError as exc:
            return ToolResult.fail(self.name, str(exc), metadata=error_metadata(exc.code))
        if path.is_dir():
            return ToolResult.fail(
                self.name,
                f"Path is a directory: {path_arg}",
                metadata=error_metadata(ToolErrorCode.INVALID_ARGUMENTS),
            )

        try:
            raw = path.read_bytes()
        except OSError as exc:
            return ToolResult.fail(
                self.name,
                f"Could not read file: {exc}",
                metadata=error_metadata(ToolErrorCode.INTERNAL_ERROR),
            )
        if is_probably_binary(raw):
            return ToolResult.fail(
                self.name,
                "Binary files cannot be read as text.",
                metadata=error_metadata(ToolErrorCode.INVALID_ARGUMENTS),
            )
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            return ToolResult.fail(
                self.name,
                "File is not valid UTF-8 text.",
                metadata=error_metadata(ToolErrorCode.INVALID_ARGUMENTS),
            )

        lines = text.splitlines(keepends=True)
        total_lines = len(text.splitlines()) if text else 0
        start_line = arguments.get("start_line")
        end_line = arguments.get("end_line")
        if start_line is not None and start_line > max(total_lines, 1):
            return ToolResult.fail(
                self.name,
                f"start_line {start_line} is outside file range.",
                metadata=error_metadata(ToolErrorCode.INVALID_ARGUMENTS),
            )
        if start_line is not None and end_line is not None and end_line < start_line:
            return ToolResult.fail(
                self.name,
                "end_line must be greater than or equal to start_line.",
                metadata=error_metadata(ToolErrorCode.INVALID_ARGUMENTS),
            )

        start_idx = (int(start_line) - 1) if start_line is not None else 0
        end_idx = int(end_line) if end_line is not None else len(lines)
        selected = lines[start_idx:end_idx]
        if arguments.get("show_line_numbers", False):
            rendered = "".join(f"{idx}: {line}" for idx, line in enumerate(selected, start_idx + 1))
        else:
            rendered = "".join(selected)

        truncated = truncate_text(rendered, self._max_output_chars)
        return ToolResult.ok(
            self.name,
            truncated.text,
            truncated=truncated.truncated,
            metadata={
                "path": self._resolver.relative(path),
                "file_size_bytes": len(raw),
                "line_count": total_lines,
                "returned_lines": len(selected),
                "original_output_chars": truncated.original_length,
                **(error_metadata(ToolErrorCode.OUTPUT_TRUNCATED) if truncated.truncated else {}),
            },
        )
