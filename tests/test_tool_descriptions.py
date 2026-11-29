"""Tests for built-in tool descriptions."""

from __future__ import annotations

from llm_cli.tools.registry import create_default_registry


def test_default_tool_order_matches_prompt_priority(tmp_path):
    registry = create_default_registry(tmp_path)
    assert [tool["name"] for tool in registry.to_api_tools()] == [
        "glob",
        "grep",
        "read_file",
        "edit_file",
        "write_file",
        "bash",
    ]


def test_tool_descriptions_are_complete_static_and_collaborative(tmp_path):
    registry = create_default_registry(tmp_path)
    required = {
        "用途",
        "适用场景",
        "不适用场景",
        "参数要点",
        "优先级",
        "配合关系",
        "失败处理",
        "重要边界",
    }
    for definition in registry.to_api_tools():
        description = definition["description"]
        lowered = description.lower()
        assert description.strip()
        assert required <= set(_present_markers(lowered, required))
        assert "cwd:" not in lowered
        assert "current date" not in lowered
        assert "2026" not in lowered


def _present_markers(text: str, markers: set[str]) -> set[str]:
    return {marker for marker in markers if marker in text}
