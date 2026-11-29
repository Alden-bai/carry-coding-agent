"""Glob tool."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from llm_cli.permissions.sensitive_paths import is_sensitive_path
from llm_cli.tools.base import BaseTool
from llm_cli.tools.errors import ToolErrorCode, ToolValidationError
from llm_cli.tools.paths import WorkspacePathResolver
from llm_cli.tools.result import ToolResult
from llm_cli.tools.validation import error_metadata

EXCLUDED_DIRS = {".git", ".venv", "venv", "__pycache__", "node_modules", "dist", "build"}


class GlobTool(BaseTool):
    name = "glob"
    description = """按 glob 模式查找工作区文件路径。

用途：在确切路径未知时定位候选文件。
适用场景：按文件名、扩展名、目录或宽泛路径模式发现文件。
不适用场景：需要文件内容时不要使用；找到路径后用 read_file，内容位置未知时用 grep。
参数要点：pattern 必填；root 用于缩小搜索范围；include_hidden 控制是否包含隐藏路径；
max_results 限制输出规模。
优先级：路径发现的首选工具，应先于 grep 或 read_file 使用。
配合关系：配合 grep 在候选文件中搜索内容，配合 read_file 读取选中文件。
失败处理：放宽 pattern，调整 root，或在相关时包含隐藏文件。
重要边界：只列出路径，跳过常见生成目录，不读取文件内容。"""
    concurrency = "safe"
    allowed_modes = frozenset({"normal", "plan"})
    path_arguments = ("root",)
    default_risk = "low"
    input_schema = {
        "type": "object",
        "properties": {
            "pattern": {"type": "string"},
            "root": {"type": "string", "default": "."},
            "include_hidden": {"type": "boolean", "default": False},
            "max_results": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 200},
        },
        "required": ["pattern"],
        "additionalProperties": False,
    }

    def __init__(self, workspace_root: str | Path) -> None:
        self._resolver = WorkspacePathResolver(workspace_root)

    def _execute(self, arguments: Mapping[str, Any]) -> ToolResult:
        pattern = str(arguments["pattern"])
        root_arg = str(arguments.get("root", "."))
        include_hidden = bool(arguments.get("include_hidden", False))
        max_results = int(arguments.get("max_results", 200))
        try:
            root = self._resolver.resolve_existing(root_arg)
        except ToolValidationError as exc:
            return ToolResult.fail(self.name, str(exc), metadata=error_metadata(exc.code))
        if not root.is_dir():
            return ToolResult.fail(
                self.name,
                f"root is not a directory: {root_arg}",
                metadata=error_metadata(ToolErrorCode.INVALID_ARGUMENTS),
            )

        matches: list[str] = []
        for path in root.glob(pattern):
            if not _is_allowed_path(path, include_hidden):
                continue
            try:
                relative = self._resolver.relative(path)
            except ValueError:
                continue
            matches.append(relative)

        matches = sorted(dict.fromkeys(matches))
        truncated = len(matches) > max_results
        returned = matches[:max_results]
        metadata = {
            "match_count": len(matches),
            "returned_count": len(returned),
            "root": self._resolver.relative(root),
        }
        if truncated:
            metadata.update(error_metadata(ToolErrorCode.OUTPUT_TRUNCATED))
        return ToolResult.ok(
            self.name,
            "\n".join(returned),
            truncated=truncated,
            metadata=metadata,
        )


def _is_allowed_path(path: Path, include_hidden: bool) -> bool:
    parts = path.parts
    if any(part in EXCLUDED_DIRS for part in parts):
        return False
    if (
        not include_hidden
        and any(part.startswith(".") for part in parts if part not in {".", ".."})
        and not _is_allowed_hidden_template(path)
    ):
        return False
    if is_sensitive_path(path):
        return False
    return True


def _is_allowed_hidden_template(path: Path) -> bool:
    lowered = path.name.lower()
    return lowered in {
        ".env.example",
        ".env.sample",
        ".env.template",
    } or lowered.startswith((".env.example.", ".env.sample.", ".env.template."))
