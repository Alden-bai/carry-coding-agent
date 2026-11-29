"""Tests for PermissionChecker mode matrix and fail-closed behavior."""

from __future__ import annotations

from pathlib import Path

import pytest

from llm_cli.permissions.checker import PermissionChecker
from llm_cli.permissions.models import PermissionDecision, PermissionMode, RuleEffect
from llm_cli.permissions.rules import PermissionRule, PermissionRuleEngine, PermissionRuleSet
from llm_cli.tools.registry import create_default_registry


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        (
            PermissionMode.DEFAULT,
            {
                "glob": "allow",
                "grep": "allow",
                "read_file": "allow",
                "write_file": "ask",
                "edit_file": "ask",
                "bash": "ask",
            },
        ),
        (
            PermissionMode.ACCEPT_EDITS,
            {
                "glob": "allow",
                "grep": "allow",
                "read_file": "allow",
                "write_file": "allow",
                "edit_file": "allow",
                "bash": "ask",
            },
        ),
        (
            PermissionMode.PLAN,
            {
                "glob": "allow",
                "grep": "allow",
                "read_file": "allow",
                "write_file": "deny",
                "edit_file": "deny",
                "bash": "deny",
            },
        ),
        (
            PermissionMode.BYPASS_PERMISSIONS,
            {
                "glob": "allow",
                "grep": "allow",
                "read_file": "allow",
                "write_file": "allow",
                "edit_file": "allow",
                "bash": "allow",
            },
        ),
    ],
)
def test_permission_mode_matrix(
    tmp_path: Path,
    mode: PermissionMode,
    expected: dict[str, str],
) -> None:
    (tmp_path / "a.txt").write_text("old", encoding="utf-8")
    calls = {
        "glob": {"pattern": "*"},
        "grep": {"query": "old"},
        "read_file": {"path": "a.txt"},
        "write_file": {"path": "new.txt", "content": "x"},
        "edit_file": {"path": "a.txt", "old_text": "old", "new_text": "new"},
        "bash": {"command": "echo ok"},
    }
    checker = PermissionChecker(
        registry=create_default_registry(tmp_path),
        workspace_root=str(tmp_path),
        mode=mode,
    )

    for tool_name, decision in expected.items():
        checked = checker.check_tool_call(f"call_{tool_name}", tool_name, calls[tool_name])
        assert checked.result.decision == PermissionDecision(decision)


def test_checker_hard_blocks_before_rules_and_sandbox(tmp_path: Path) -> None:
    allow_bash = PermissionRule(
        id="allow-bash",
        effect=RuleEffect.ALLOW,
        tools=("bash",),
        commands=("*",),
        reason="allow everything",
    )
    checker = PermissionChecker(
        registry=create_default_registry(tmp_path),
        workspace_root=str(tmp_path),
        mode=PermissionMode.BYPASS_PERMISSIONS,
        rules=PermissionRuleEngine(user=PermissionRuleSet("user", (allow_bash,))),
    )
    dangerous = checker.check_tool_call("c", "bash", {"command": "sudo rm -rf /"})
    assert dangerous.result.decision == PermissionDecision.DENY
    assert dangerous.result.reason_code == "dangerous_command_blocked"
    escaped = checker.check_tool_call("r", "read_file", {"path": "../outside"})
    assert escaped.result.decision == PermissionDecision.DENY
    assert escaped.result.reason_code in {"path_outside_workspace", "invalid_tool_arguments"}


def test_checker_fail_closed_on_internal_error(tmp_path: Path) -> None:
    checker = PermissionChecker(
        registry=create_default_registry(tmp_path),
        workspace_root=str(tmp_path),
        mode=PermissionMode.ACCEPT_EDITS,
    )
    checker._path_sandbox = object()  # type: ignore[attr-defined]  # noqa: SLF001
    result = checker.check_tool_call("c", "write_file", {"path": "a.txt", "content": "x"})
    assert result.result.decision == PermissionDecision.DENY
    assert result.result.reason_code == "permission_internal_error"


@pytest.mark.parametrize(
    ("tool_name", "arguments"),
    [
        ("read_file", {"path": ".env"}),
        ("write_file", {"path": ".env", "content": "x"}),
        ("edit_file", {"path": ".env", "old_text": "x", "new_text": "y"}),
        ("grep", {"query": "anything", "path": ".env"}),
    ],
)
def test_sensitive_paths_are_hard_denied_in_yolo(
    tmp_path: Path,
    tool_name: str,
    arguments: dict[str, object],
) -> None:
    (tmp_path / ".env").write_text("LLM_API_KEY=test-placeholder\n", encoding="utf-8")
    checker = PermissionChecker(
        registry=create_default_registry(tmp_path),
        workspace_root=str(tmp_path),
        mode=PermissionMode.BYPASS_PERMISSIONS,
    )

    checked = checker.check_tool_call("call", tool_name, arguments)

    assert checked.result.decision == PermissionDecision.DENY
    assert checked.result.reason_code == "sensitive_path_blocked"


def test_sensitive_templates_are_allowed(tmp_path: Path) -> None:
    (tmp_path / ".env.example").write_text("LLM_API_KEY=placeholder\n", encoding="utf-8")
    checker = PermissionChecker(
        registry=create_default_registry(tmp_path),
        workspace_root=str(tmp_path),
        mode=PermissionMode.BYPASS_PERMISSIONS,
    )

    checked = checker.check_tool_call("call", "read_file", {"path": ".env.example"})

    assert checked.result.decision == PermissionDecision.ALLOW


@pytest.mark.parametrize(
    "command",
    [
        "cat .env",
        "head .env",
        "tail .env",
        "less .env",
        "more .env",
        "grep KEY .env",
        "sed -n '1p' .env",
        "awk '{print $1}' .env",
        "base64 .env",
        "cp .env backup.env",
        "python -c \"open('.env').read()\"",
    ],
)
def test_bash_direct_sensitive_file_access_is_hard_denied(
    tmp_path: Path,
    command: str,
) -> None:
    (tmp_path / ".env").write_text("LLM_API_KEY=test-placeholder\n", encoding="utf-8")
    checker = PermissionChecker(
        registry=create_default_registry(tmp_path),
        workspace_root=str(tmp_path),
        mode=PermissionMode.BYPASS_PERMISSIONS,
    )

    checked = checker.check_tool_call("call", "bash", {"command": command})

    assert checked.result.decision == PermissionDecision.DENY
    assert checked.result.reason_code == "sensitive_path_blocked"


def test_yolo_still_denies_outside_workspace_and_symlink_escape(tmp_path: Path) -> None:
    outside = tmp_path.parent / f"{tmp_path.name}-outside.txt"
    outside.write_text("outside", encoding="utf-8")
    link = tmp_path / "outside-link"
    link.symlink_to(outside)
    checker = PermissionChecker(
        registry=create_default_registry(tmp_path),
        workspace_root=str(tmp_path),
        mode=PermissionMode.BYPASS_PERMISSIONS,
    )

    escaped = checker.check_tool_call("outside", "read_file", {"path": "../outside.txt"})
    via_link = checker.check_tool_call("link", "read_file", {"path": "outside-link"})

    assert escaped.result.decision == PermissionDecision.DENY
    assert escaped.result.reason_code in {"path_outside_workspace", "invalid_tool_arguments"}
    assert via_link.result.decision == PermissionDecision.DENY
    assert via_link.result.reason_code == "symlink_escape_blocked"


def test_project_rules_take_precedence_over_user_rules(tmp_path: Path) -> None:
    user_deny = PermissionRule(
        id="user-deny-bash",
        effect=RuleEffect.DENY,
        tools=("bash",),
        commands=("*",),
        reason="user denies bash",
    )
    project_allow = PermissionRule(
        id="project-allow-pytest",
        effect=RuleEffect.ALLOW,
        tools=("bash",),
        commands=("pytest tests/ -q",),
        reason="project allows pytest",
    )
    checker = PermissionChecker(
        registry=create_default_registry(tmp_path),
        workspace_root=str(tmp_path),
        mode=PermissionMode.DEFAULT,
        rules=PermissionRuleEngine(
            user=PermissionRuleSet("user", (user_deny,)),
            project=PermissionRuleSet("project", (project_allow,)),
        ),
    )

    checked = checker.check_tool_call("call", "bash", {"command": "pytest tests/ -q"})

    assert checked.result.decision == PermissionDecision.ALLOW
    assert checked.result.matched_rule_id == "project-allow-pytest"


def test_session_allow_is_precise_and_cannot_override_hard_safety(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("old", encoding="utf-8")
    (tmp_path / ".env").write_text("OPENAI_API_KEY=test-placeholder\n", encoding="utf-8")
    checker = PermissionChecker(
        registry=create_default_registry(tmp_path),
        workspace_root=str(tmp_path),
        mode=PermissionMode.DEFAULT,
    )
    first = checker.check_tool_call(
        "write-a",
        "write_file",
        {"path": "a.txt", "content": "new", "overwrite": True},
    )
    assert first.result.decision == PermissionDecision.ASK

    checker.allow_for_session(first)

    same = checker.check_tool_call(
        "write-a-again",
        "write_file",
        {"path": "a.txt", "content": "newer", "overwrite": True},
    )
    different_path = checker.check_tool_call(
        "write-b",
        "write_file",
        {"path": "b.txt", "content": "new"},
    )
    dangerous = checker.check_tool_call("danger", "bash", {"command": "rm -rf /"})
    sensitive = checker.check_tool_call("secret", "read_file", {"path": ".env"})

    assert same.result.decision == PermissionDecision.ALLOW
    assert different_path.result.decision == PermissionDecision.ASK
    assert dangerous.result.reason_code == "dangerous_command_blocked"
    assert sensitive.result.reason_code == "sensitive_path_blocked"


def test_session_allow_disappears_with_new_checker(tmp_path: Path) -> None:
    checker = PermissionChecker(
        registry=create_default_registry(tmp_path),
        workspace_root=str(tmp_path),
        mode=PermissionMode.DEFAULT,
    )
    first = checker.check_tool_call("write-a", "write_file", {"path": "a.txt", "content": "x"})
    checker.allow_for_session(first)

    restarted = PermissionChecker(
        registry=create_default_registry(tmp_path),
        workspace_root=str(tmp_path),
        mode=PermissionMode.DEFAULT,
    )
    checked = restarted.check_tool_call(
        "write-a-again",
        "write_file",
        {"path": "a.txt", "content": "x"},
    )

    assert checked.result.decision == PermissionDecision.ASK
