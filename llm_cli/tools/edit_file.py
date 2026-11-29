"""EditFile tool."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from llm_cli.tools.base import BaseTool
from llm_cli.tools.common import is_probably_binary
from llm_cli.tools.errors import ToolErrorCode, ToolValidationError
from llm_cli.tools.paths import WorkspacePathResolver
from llm_cli.tools.result import ToolResult
from llm_cli.tools.validation import error_metadata


class EditFileTool(BaseTool):
    name = "edit_file"
    path_arguments = ("path",)
    mutates_filesystem = True
    default_risk = "medium"
    description = """在工作区 UTF-8 文本文件中替换精确文本。

用途：在不重写整个文件的情况下进行精确局部修改。
适用场景：目标文件已经读取，并且需要替换一个具体的 old_text。
不适用场景：新建文件、替换未知完整文件或大范围重写时不要使用；新文件或完整内容
已知的全量替换使用 write_file。
参数要点：path、old_text、new_text 必填；old_text 必须非空且尽量唯一；
replace_all 只用于有意替换多个匹配。
优先级：先用 glob/grep 定位，再用 read_file 检查，最后用 edit_file 做局部修改。
配合关系：编辑前先 read_file；用 grep 查找唯一锚点；编辑后用 bash 运行测试。
失败处理：读取更多上下文，让 old_text 更精确，或显式处理多处匹配。
重要边界：只编辑工作区内文本文件，并依赖当前文件内容的精确匹配。"""
    input_schema = {
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "old_text": {"type": "string"},
            "new_text": {"type": "string"},
            "replace_all": {"type": "boolean", "default": False},
        },
        "required": ["path", "old_text", "new_text"],
        "additionalProperties": False,
    }

    def __init__(self, workspace_root: str | Path) -> None:
        self._resolver = WorkspacePathResolver(workspace_root)

    def _execute(self, arguments: Mapping[str, Any]) -> ToolResult:
        old_text = str(arguments["old_text"])
        if old_text == "":
            return ToolResult.fail(
                self.name,
                "old_text must not be empty.",
                metadata=error_metadata(ToolErrorCode.INVALID_ARGUMENTS),
            )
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

        raw = path.read_bytes()
        if is_probably_binary(raw):
            return ToolResult.fail(
                self.name,
                "Binary files cannot be edited as text.",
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

        count = text.count(old_text)
        if count == 0:
            return ToolResult.fail(
                self.name,
                "old_text was not found.",
                metadata=error_metadata(ToolErrorCode.NO_MATCH),
            )
        replace_all = bool(arguments.get("replace_all", False))
        if count > 1 and not replace_all:
            return ToolResult.fail(
                self.name,
                f"old_text matched {count} times; set replace_all=true to replace all.",
                metadata=error_metadata(ToolErrorCode.MULTIPLE_MATCHES, match_count=count),
            )

        replacement_count = count if replace_all else 1
        updated = text.replace(old_text, str(arguments["new_text"]), replacement_count)
        try:
            path.write_text(updated, encoding="utf-8")
        except OSError as exc:
            return ToolResult.fail(
                self.name,
                f"Could not write edited file: {exc}",
                metadata=error_metadata(ToolErrorCode.INTERNAL_ERROR),
            )

        return ToolResult.ok(
            self.name,
            f"Replaced {replacement_count} occurrence(s) in {self._resolver.relative(path)}.",
            metadata={
                "path": self._resolver.relative(path),
                "replacement_count": replacement_count,
            },
        )
