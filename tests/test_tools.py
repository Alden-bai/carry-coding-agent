"""Tests for local tool framework and built-in tools."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from llm_cli.tools.base import BaseTool
from llm_cli.tools.bash import BashTool, CommandResult
from llm_cli.tools.edit_file import EditFileTool
from llm_cli.tools.errors import ToolErrorCode
from llm_cli.tools.glob_tool import GlobTool
from llm_cli.tools.grep import GrepTool
from llm_cli.tools.paths import WorkspacePathResolver
from llm_cli.tools.read_file import ReadFileTool
from llm_cli.tools.registry import ToolRegistry, create_default_registry
from llm_cli.tools.result import ToolResult
from llm_cli.tools.write_file import WriteFileTool


class FakeTool(BaseTool):
    name = "fake"
    description = "Fake tool"
    input_schema = {
        "type": "object",
        "properties": {"value": {"type": "string"}},
        "required": ["value"],
        "additionalProperties": False,
    }

    def _execute(self, arguments: Mapping[str, Any]) -> ToolResult:
        return ToolResult.ok(self.name, str(arguments["value"]), metadata={"seen": True})


class ExplodingTool(FakeTool):
    name = "explode"

    def _execute(self, arguments: Mapping[str, Any]) -> ToolResult:
        raise RuntimeError("boom")


def test_tool_result_serializable_and_requires_error_for_failure():
    result = ToolResult.ok("x", metadata={"a": 1})
    assert json.loads(json.dumps(result.to_dict()))["metadata"] == {"a": 1}
    with pytest.raises(ValueError):
        ToolResult(tool_name="x", success=False)


def test_base_tool_validation_and_exception_guard():
    assert FakeTool().execute({"value": "ok"}).success
    missing = FakeTool().execute({})
    assert not missing.success
    assert missing.metadata["error_code"] == ToolErrorCode.INVALID_ARGUMENTS
    extra = FakeTool().execute({"value": "ok", "extra": 1})
    assert not extra.success
    exploded = ExplodingTool().execute({"value": "ok"})
    assert not exploded.success
    assert exploded.metadata["error_code"] == ToolErrorCode.INTERNAL_ERROR


def test_workspace_resolver_blocks_parent_absolute_and_symlink_escape(tmp_path):
    inside = tmp_path / "inside.txt"
    inside.write_text("ok", encoding="utf-8")
    outside = tmp_path.parent / "outside.txt"
    outside.write_text("bad", encoding="utf-8")
    link = tmp_path / "link"
    link.symlink_to(outside)
    resolver = WorkspacePathResolver(tmp_path)
    assert resolver.resolve_existing("inside.txt") == inside.resolve()
    with pytest.raises(Exception):
        resolver.resolve_existing("../outside.txt")
    with pytest.raises(Exception):
        resolver.resolve_existing(str(outside))
    with pytest.raises(Exception):
        resolver.resolve_existing("link")


def test_read_file_success_ranges_line_numbers_unicode_and_truncation(tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("one\n二\nthree\n" + ("long line\n" * 10), encoding="utf-8")
    tool = ReadFileTool(tmp_path, max_output_chars=80)
    one_line = tool.execute({"path": "a.txt", "start_line": 2, "end_line": 2})
    assert one_line.success
    assert one_line.output == "二\n"
    numbered = tool.execute({"path": "a.txt", "show_line_numbers": True})
    assert numbered.success
    assert numbered.truncated
    assert "1: one" in numbered.output


def test_read_file_failures(tmp_path):
    (tmp_path / "dir").mkdir()
    (tmp_path / "bin").write_bytes(b"a\x00b")
    tool = ReadFileTool(tmp_path)
    assert tool.execute({"path": "missing"}).metadata["error_code"] == ToolErrorCode.FILE_NOT_FOUND
    assert not tool.execute({"path": "dir"}).success
    assert not tool.execute({"path": "bin"}).success
    assert not tool.execute({"path": "../x"}).success
    (tmp_path / "a.txt").write_text("one\n", encoding="utf-8")
    assert not tool.execute({"path": "a.txt", "start_line": 5}).success
    assert not tool.execute({"path": "a.txt", "start_line": 2, "end_line": 1}).success


def test_write_file_create_overwrite_parent_and_failures(tmp_path):
    tool = WriteFileTool(tmp_path)
    result = tool.execute({"path": "nested/a.txt", "content": "你好"})
    assert result.success
    assert (tmp_path / "nested/a.txt").read_text(encoding="utf-8") == "你好"
    assert "Content:\n你好" in result.output
    assert result.metadata["content_preview"] == "你好"
    assert not tool.execute({"path": "nested/a.txt", "content": "x"}).success
    overwrite = tool.execute({"path": "nested/a.txt", "content": "", "overwrite": True})
    assert overwrite.success
    assert (tmp_path / "nested/a.txt").read_text(encoding="utf-8") == ""
    no_parent = tool.execute({"path": "other/b.txt", "content": "x", "create_parent_dirs": False})
    assert not no_parent.success
    assert not tool.execute({"path": "nested", "content": "x", "overwrite": True}).success
    assert not tool.execute({"path": "../escape.txt", "content": "x"}).success


def test_edit_file_exact_unique_replace_all_and_failures(tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("alpha\nbeta\nalpha\n", encoding="utf-8")
    tool = EditFileTool(tmp_path)
    multi = tool.execute({"path": "a.txt", "old_text": "alpha", "new_text": "x"})
    assert not multi.success
    assert multi.metadata["error_code"] == ToolErrorCode.MULTIPLE_MATCHES
    all_result = tool.execute(
        {"path": "a.txt", "old_text": "alpha", "new_text": "γ", "replace_all": True}
    )
    assert all_result.success
    assert path.read_text(encoding="utf-8") == "γ\nbeta\nγ\n"
    delete = tool.execute({"path": "a.txt", "old_text": "beta\n", "new_text": ""})
    assert delete.success
    assert path.read_text(encoding="utf-8") == "γ\nγ\n"
    assert not tool.execute({"path": "a.txt", "old_text": "", "new_text": "x"}).success
    assert not tool.execute({"path": "a.txt", "old_text": "missing", "new_text": "x"}).success
    assert not tool.execute({"path": "../x", "old_text": "a", "new_text": "b"}).success


def test_bash_success_failure_timeout_cwd_and_truncation(tmp_path):
    def executor(command: str, cwd: Path, timeout: float) -> CommandResult:
        if command == "timeout":
            return CommandResult("", "late", -1, 10, timed_out=True)
        if command == "fail":
            return CommandResult("", "bad", 7, 3)
        return CommandResult("abcdef", "", 0, 2)

    tool = BashTool(tmp_path, max_output_chars=12, executor=executor)
    ok = tool.execute({"command": "echo ok"})
    assert ok.success
    assert ok.exit_code == 0
    assert ok.truncated
    assert not tool.execute({"command": ""}).success
    failed = tool.execute({"command": "fail"})
    assert failed.metadata["error_code"] == ToolErrorCode.COMMAND_FAILED
    timed = tool.execute({"command": "timeout"})
    assert timed.metadata["error_code"] == ToolErrorCode.COMMAND_TIMEOUT
    assert not tool.execute({"command": "echo ok", "cwd": "../"}).success


def test_glob_search_sorting_excludes_hidden_and_limits(tmp_path):
    (tmp_path / "a.py").write_text("", encoding="utf-8")
    (tmp_path / "b.py").write_text("", encoding="utf-8")
    (tmp_path / ".hidden.py").write_text("", encoding="utf-8")
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "c.py").write_text("", encoding="utf-8")
    tool = GlobTool(tmp_path)
    result = tool.execute({"pattern": "*.py"})
    assert result.output.splitlines() == ["a.py", "b.py"]
    hidden = tool.execute({"pattern": "*.py", "include_hidden": True, "max_results": 2})
    assert hidden.truncated
    assert ".hidden.py" in hidden.output
    assert tool.execute({"pattern": "*.none"}).success
    assert not tool.execute({"pattern": "*", "root": "../"}).success


def test_glob_filters_sensitive_files_but_keeps_env_templates(tmp_path):
    (tmp_path / ".env").write_text("LLM_API_KEY=test-placeholder\n", encoding="utf-8")
    (tmp_path / ".env.production").write_text("LLM_API_KEY=test-placeholder\n", encoding="utf-8")
    (tmp_path / ".env.example").write_text("LLM_API_KEY=placeholder\n", encoding="utf-8")
    tool = GlobTool(tmp_path)

    result = tool.execute({"pattern": ".env*"})

    assert result.success
    assert ".env.example" in result.output
    assert ".env\n" not in result.output + "\n"
    assert ".env.production" not in result.output


def test_grep_text_regex_context_binary_include_and_limits(tmp_path):
    (tmp_path / "a.txt").write_text("Alpha\nbeta\nGamma\n", encoding="utf-8")
    (tmp_path / "b.md").write_text("alpha\n", encoding="utf-8")
    (tmp_path / "bin.txt").write_bytes(b"a\x00alpha")
    tool = GrepTool(tmp_path)
    insensitive = tool.execute({"query": "alpha", "case_sensitive": False})
    assert insensitive.success
    assert "a.txt:1" in insensitive.output
    regex = tool.execute({"query": "A.*a", "regex": True, "include": "*.txt", "context_lines": 1})
    assert regex.success
    assert "a.txt:1" in regex.output
    limited = tool.execute({"query": "a", "case_sensitive": False, "max_results": 1})
    assert limited.truncated
    invalid_regex = tool.execute({"query": "[", "regex": True})
    assert invalid_regex.metadata["error_code"] == ToolErrorCode.INVALID_REGEX
    assert not tool.execute({"query": "x", "path": "../"}).success


def test_tool_registry_register_disable_execute_and_api_conversion(tmp_path):
    registry = ToolRegistry()
    registry.register(FakeTool())
    with pytest.raises(ValueError):
        registry.register(FakeTool())
    assert registry.list_enabled()[0].name == "fake"
    assert registry.to_api_tools()[0]["name"] == "fake"
    assert registry.execute("fake", {"value": "ok"}).success
    registry.disable("fake")
    assert registry.list_enabled() == []
    disabled = registry.execute("fake", {"value": "ok"})
    assert disabled.metadata["error_code"] == ToolErrorCode.TOOL_DISABLED
    assert registry.execute("missing", {}).metadata["error_code"] == ToolErrorCode.TOOL_NOT_FOUND
    registry.enable("fake")
    registry.unregister("fake")
    default = create_default_registry(tmp_path, disabled_tools=["bash"])
    names = [tool["name"] for tool in default.to_api_tools()]
    assert names == ["glob", "grep", "read_file", "edit_file", "write_file"]
