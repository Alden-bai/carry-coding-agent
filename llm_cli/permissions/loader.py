"""TOML loading for layered permission rules."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from llm_cli.permissions.rules import (
    PermissionRuleEngine,
    PermissionRuleError,
    PermissionRuleSet,
    parse_rule,
)


@dataclass(frozen=True, slots=True)
class PermissionRulePaths:
    user: Path
    project: Path
    local: Path


def default_rule_paths(workspace_root: str | Path) -> PermissionRulePaths:
    workspace = Path(workspace_root).expanduser().resolve()
    return PermissionRulePaths(
        user=Path("~/.config/llm-cli/permissions.toml").expanduser(),
        project=workspace / ".mewcode" / "permissions.toml",
        local=workspace / ".mewcode" / "permissions.local.toml",
    )


def load_permission_rules(
    paths: PermissionRulePaths,
    *,
    known_tools: set[str],
) -> PermissionRuleEngine:
    return PermissionRuleEngine(
        user=load_rule_set(paths.user, layer="user", known_tools=known_tools),
        project=load_rule_set(paths.project, layer="project", known_tools=known_tools),
        local=load_rule_set(paths.local, layer="local", known_tools=known_tools),
    )


def load_rule_set(path: str | Path, *, layer: str, known_tools: set[str]) -> PermissionRuleSet:
    rule_path = Path(path).expanduser()
    source = f"{layer}:{rule_path}"
    if not rule_path.exists():
        return PermissionRuleSet(source=source)
    try:
        with rule_path.open("rb") as handle:
            data = tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        line = getattr(exc, "lineno", None)
        location = f" at line {line}" if line is not None else ""
        raise PermissionRuleError(f"{source}: invalid TOML{location}") from exc
    except OSError as exc:
        raise PermissionRuleError(
            f"{source}: could not read rule file: {type(exc).__name__}"
        ) from exc
    if not isinstance(data, dict):
        raise PermissionRuleError(f"{source}: rule file must contain a TOML table")
    unknown_top = sorted(set(data) - {"version", "rules"})
    if unknown_top:
        raise PermissionRuleError(f"{source}: unknown top-level field: {unknown_top[0]}")
    if data.get("version") != 1:
        raise PermissionRuleError(f"{source}: version must be 1")
    raw_rules = data.get("rules", [])
    if not isinstance(raw_rules, list):
        raise PermissionRuleError(f"{source}: rules must be a list")
    parsed = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_rules, start=1):
        if not isinstance(raw, dict):
            raise PermissionRuleError(f"{source}: rule #{index} must be a table")
        rule = parse_rule(raw, source=source, known_tools=known_tools)
        if rule.id in seen:
            raise PermissionRuleError(f"{source}: duplicate rule id: {rule.id}")
        seen.add(rule.id)
        parsed.append(rule)
    return PermissionRuleSet(source=source, rules=tuple(parsed))
