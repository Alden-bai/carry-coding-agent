"""Grep tool implemented with Python standard library."""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from llm_cli.permissions.sensitive_paths import is_sensitive_path
from llm_cli.tools.base import BaseTool
from llm_cli.tools.common import is_probably_binary
from llm_cli.tools.errors import ToolErrorCode, ToolValidationError
from llm_cli.tools.glob_tool import EXCLUDED_DIRS
from llm_cli.tools.paths import WorkspacePathResolver
from llm_cli.tools.result import ToolResult
from llm_cli.tools.validation import error_metadata

MAX_LINE_CHARS = 500


class GrepTool(BaseTool):
    name = "grep"
    description = """在工作区 UTF-8 文本文件中搜索文本或正则表达式。

用途：在内容位置未知时定位符号、文本、配置键和调用点。
适用场景：知道要搜索什么，但不知道在哪个文件或哪一行。
不适用场景：确切路径和行号范围已知时不要使用，应使用 read_file；只知道文件名或
路径模式时先用 glob。
参数要点：query 必填；regex 控制是否使用正则；path/include 缩小范围；
context_lines 和 max_results 控制输出规模。
优先级：路径发现用 glob 之后、读取精确上下文用 read_file 之前使用。
配合关系：配合 glob 缩小候选文件，配合 read_file 查看完整上下文。
失败处理：调整大小写敏感、regex 模式、include 模式或搜索路径。
重要边界：只搜索工作区内文本文件，不修改文件。"""
    concurrency = "safe"
    allowed_modes = frozenset({"normal", "plan"})
    path_arguments = ("path",)
    default_risk = "low"
    input_schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "path": {"type": "string", "default": "."},
            "regex": {"type": "boolean", "default": False},
            "case_sensitive": {"type": "boolean", "default": True},
            "include": {"type": "string"},
            "context_lines": {"type": "integer", "minimum": 0, "maximum": 10, "default": 0},
            "max_results": {"type": "integer", "minimum": 1, "maximum": 1000, "default": 200},
        },
        "required": ["query"],
        "additionalProperties": False,
    }

    def __init__(self, workspace_root: str | Path) -> None:
        self._resolver = WorkspacePathResolver(workspace_root)

    def _execute(self, arguments: Mapping[str, Any]) -> ToolResult:
        query = str(arguments["query"])
        path_arg = str(arguments.get("path", "."))
        regex = bool(arguments.get("regex", False))
        case_sensitive = bool(arguments.get("case_sensitive", True))
        include = arguments.get("include")
        context_lines = int(arguments.get("context_lines", 0))
        max_results = int(arguments.get("max_results", 200))

        try:
            root = self._resolver.resolve_existing(path_arg)
        except ToolValidationError as exc:
            return ToolResult.fail(self.name, str(exc), metadata=error_metadata(exc.code))

        try:
            matcher = _build_matcher(query, regex, case_sensitive)
        except re.error as exc:
            return ToolResult.fail(
                self.name,
                f"Invalid regular expression: {exc}",
                metadata=error_metadata(ToolErrorCode.INVALID_REGEX),
            )

        results: list[str] = []
        match_count = 0
        for file_path in _iter_files(root):
            if include and not fnmatch.fnmatch(file_path.name, str(include)):
                continue
            text = _read_text_file(file_path)
            if text is None:
                continue
            lines = text.splitlines()
            for idx, line in enumerate(lines, start=1):
                if not matcher(line):
                    continue
                match_count += 1
                if len(results) < max_results:
                    results.extend(
                        _format_match(
                            self._resolver.relative(file_path),
                            idx,
                            line,
                            lines,
                            context_lines,
                        )
                    )
        truncated = match_count > max_results
        metadata = {"match_count": match_count, "returned_count": min(match_count, max_results)}
        if truncated:
            metadata.update(error_metadata(ToolErrorCode.OUTPUT_TRUNCATED))
        return ToolResult.ok(
            self.name,
            "\n".join(results),
            truncated=truncated,
            metadata=metadata,
        )


def _build_matcher(query: str, regex: bool, case_sensitive: bool):
    if regex:
        flags = 0 if case_sensitive else re.IGNORECASE
        compiled = re.compile(query, flags=flags)
        return lambda line: compiled.search(line) is not None
    needle = query if case_sensitive else query.lower()
    return lambda line: needle in (line if case_sensitive else line.lower())


def _iter_files(root: Path) -> Iterable[Path]:
    if root.is_file():
        if not is_sensitive_path(root):
            yield root
        return
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in EXCLUDED_DIRS for part in path.parts):
            continue
        if is_sensitive_path(path):
            continue
        yield path


def _read_text_file(path: Path) -> str | None:
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if is_probably_binary(raw):
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _format_match(
    relative_path: str,
    line_number: int,
    line: str,
    lines: list[str],
    context_lines: int,
) -> list[str]:
    rendered: list[str] = []
    if context_lines:
        start = max(1, line_number - context_lines)
        end = min(len(lines), line_number + context_lines)
        for number in range(start, end + 1):
            marker = ":" if number == line_number else "-"
            rendered.append(f"{relative_path}{marker}{number}: {_clip_line(lines[number - 1])}")
        return rendered
    rendered.append(f"{relative_path}:{line_number}: {_clip_line(line)}")
    return rendered


def _clip_line(line: str) -> str:
    if len(line) <= MAX_LINE_CHARS:
        return line
    return line[:MAX_LINE_CHARS] + "..."
