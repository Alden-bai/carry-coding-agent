"""Tests for TOML permission rules and layered priority."""

from __future__ import annotations

from pathlib import Path

import pytest

from llm_cli.permissions.loader import PermissionRulePaths, load_permission_rules
from llm_cli.permissions.models import PermissionMode, RuleEffect
from llm_cli.permissions.rules import PermissionRuleError

KNOWN_TOOLS = {"read_file", "write_file", "edit_file", "glob", "grep", "bash"}


def _write(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


def test_rule_priority_and_first_match(tmp_path: Path) -> None:
    user = _write(
        tmp_path / "user.toml",
        """
version = 1
[[rules]]
id = "user-deny"
effect = "deny"
tools = ["bash"]
commands = ["pytest*"]
reason = "user wins"
""",
    )
    project = _write(
        tmp_path / "project.toml",
        """
version = 1
[[rules]]
id = "project-allow"
effect = "allow"
tools = ["bash"]
commands = ["pytest*"]
reason = "project loses"
""",
    )
    local = _write(tmp_path / "local.toml", "version = 1\n")
    engine = load_permission_rules(
        PermissionRulePaths(user=user, project=project, local=local),
        known_tools=KNOWN_TOOLS,
    )
    matched = engine.first_match(
        tool_name="bash",
        command="pytest tests/ -q",
        relative_paths=(),
        mode=PermissionMode.ACCEPT_EDITS,
    )
    assert matched is not None
    assert matched[0] == "project"
    assert matched[1].id == "project-allow"
    assert matched[1].effect == RuleEffect.ALLOW


def test_rule_globs_modes_disabled_and_errors(tmp_path: Path) -> None:
    rules = _write(
        tmp_path / "rules.toml",
        """
version = 1
[[rules]]
id = "disabled"
effect = "deny"
tools = ["write_file"]
paths = ["docs/**"]
reason = "disabled"
enabled = false

[[rules]]
id = "ask-docs"
effect = "ask"
tools = ["write_*"]
paths = ["docs/**"]
modes = ["accept_edits"]
reason = "docs ask"
""",
    )
    empty = tmp_path / "missing.toml"
    engine = load_permission_rules(
        PermissionRulePaths(user=empty, project=rules, local=empty),
        known_tools=KNOWN_TOOLS,
    )
    matched = engine.first_match(
        tool_name="write_file",
        relative_paths=("docs/a.md",),
        command=None,
        mode=PermissionMode.ACCEPT_EDITS,
    )
    assert matched is not None
    assert matched[1].id == "ask-docs"

    bad = _write(
        tmp_path / "bad.toml",
        """
version = 1
[[rules]]
id = "bad"
effect = "allow"
tools = ["nope"]
reason = "bad"
""",
    )
    with pytest.raises(PermissionRuleError, match="unknown tool"):
        load_permission_rules(
            PermissionRulePaths(user=bad, project=empty, local=empty),
            known_tools=KNOWN_TOOLS,
        )


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (
            """
version = 1
[[rules]]
id = "dup"
effect = "allow"
tools = ["bash"]
reason = "one"
[[rules]]
id = "dup"
effect = "deny"
tools = ["bash"]
reason = "two"
""",
            "duplicate rule id",
        ),
        (
            """
version = 1
[[rules]]
id = "bad-effect"
effect = "maybe"
tools = ["bash"]
reason = "bad"
""",
            "unknown rule effect",
        ),
        (
            """
version = 1
[[rules]]
id = "bad-mode"
effect = "allow"
tools = ["bash"]
modes = ["maybe"]
reason = "bad"
""",
            "unknown permission mode",
        ),
        (
            """
version = 1
[[rules]]
id = "empty"
effect = "allow"
reason = "bad"
""",
            "no match conditions",
        ),
        (
            """
version = 1
[[rules]]
id = "unknown-field"
effect = "allow"
tools = ["bash"]
reason = "bad"
extra = true
""",
            "unknown rule field",
        ),
    ],
)
def test_rule_loader_rejects_invalid_files(tmp_path: Path, body: str, message: str) -> None:
    bad = _write(tmp_path / f"{message}.toml", body)
    missing = tmp_path / "missing.toml"
    with pytest.raises(PermissionRuleError, match=message):
        load_permission_rules(
            PermissionRulePaths(user=bad, project=missing, local=missing),
            known_tools=KNOWN_TOOLS,
        )
