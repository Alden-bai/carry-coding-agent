"""WriteFile tool."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from llm_cli.tools.base import BaseTool
from llm_cli.tools.common import truncate_text
from llm_cli.tools.errors import ToolErrorCode, ToolValidationError
from llm_cli.tools.paths import WorkspacePathResolver
from llm_cli.tools.result import ToolResult
from llm_cli.tools.validation import error_metadata

WRITE_FILE_PREVIEW_CHARS = 2_000


class WriteFileTool(BaseTool):
    name = "write_file"
    path_arguments = ("path",)
    mutates_filesystem = True
    default_risk = "medium"
    description = """向工作区文件写入 UTF-8 文本。

用途：新建文件，或在明确需要时完整替换整个文件。
适用场景：请求目标是新文件、空文件，或完整内容已知的全量覆盖。
不适用场景：对已有文件做小范围局部修改时不要使用；应先 read_file，再 edit_file。
参数要点：path 和完整 content 必填；覆盖已有文件必须设置 overwrite=true；
create_parent_dirs 控制是否创建缺失父目录。
优先级：经过 glob/grep/read_file 后，局部修改优先 edit_file；只有新建文件或完整替换
才用 write_file。
配合关系：覆盖前用 read_file 确认现有内容；小改动用 edit_file；写入后只用 bash
执行验证命令。
失败处理：如果文件已存在，确认是否确实要覆盖；如果父目录缺失，允许
create_parent_dirs 或选择有效路径。
重要边界：只写入工作区内文件；覆盖已有文件时必须提供完整内容。"""
    input_schema = {
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "content": {"type": "string"},
            "overwrite": {"type": "boolean", "default": False},
            "create_parent_dirs": {"type": "boolean", "default": True},
        },
        "required": ["path", "content"],
        "additionalProperties": False,
    }

    def __init__(self, workspace_root: str | Path) -> None:
        self._resolver = WorkspacePathResolver(workspace_root)

    def _execute(self, arguments: Mapping[str, Any]) -> ToolResult:
        path_arg = str(arguments["path"])
        try:
            path = self._resolver.resolve_target(path_arg)
        except ToolValidationError as exc:
            return ToolResult.fail(self.name, str(exc), metadata=error_metadata(exc.code))

        if path.exists() and path.is_dir():
            return ToolResult.fail(
                self.name,
                f"Path is a directory: {path_arg}",
                metadata=error_metadata(ToolErrorCode.INVALID_ARGUMENTS),
            )
        if path.exists() and not arguments.get("overwrite", False):
            return ToolResult.fail(
                self.name,
                f"File already exists: {path_arg}",
                metadata=error_metadata(ToolErrorCode.FILE_EXISTS),
            )
        if not path.parent.exists():
            if arguments.get("create_parent_dirs", True):
                try:
                    path.parent.mkdir(parents=True, exist_ok=True)
                except OSError as exc:
                    return ToolResult.fail(
                        self.name,
                        f"Could not create parent directory: {exc}",
                        metadata=error_metadata(ToolErrorCode.INTERNAL_ERROR),
                    )
            else:
                return ToolResult.fail(
                    self.name,
                    f"Parent directory does not exist: {path.parent}",
                    metadata=error_metadata(ToolErrorCode.FILE_NOT_FOUND),
                )

        content = str(arguments["content"])
        try:
            path.write_text(content, encoding="utf-8")
        except OSError as exc:
            return ToolResult.fail(
                self.name,
                f"Could not write file: {exc}",
                metadata=error_metadata(ToolErrorCode.INTERNAL_ERROR),
            )
        preview = truncate_text(content, WRITE_FILE_PREVIEW_CHARS)
        output = f"Wrote {len(content)} characters to {self._resolver.relative(path)}."
        if content:
            output = f"{output}\n\nContent:\n{preview.text}"
        return ToolResult.ok(
            self.name,
            output,
            truncated=preview.truncated,
            metadata={
                "path": self._resolver.relative(path),
                "characters_written": len(content),
                "bytes_written": len(content.encode("utf-8")),
                "content_preview": preview.text,
                "content_preview_truncated": preview.truncated,
                "content_preview_original_chars": preview.original_length,
                **(error_metadata(ToolErrorCode.OUTPUT_TRUNCATED) if preview.truncated else {}),
            },
        )
