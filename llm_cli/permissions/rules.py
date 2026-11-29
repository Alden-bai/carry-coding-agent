"""Permission rule model and deterministic matching."""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass
from typing import Any

from llm_cli.permissions.models import PermissionMode, RuleEffect


class PermissionRuleError(ValueError):
    """Raised for invalid permission rule configuration."""


@dataclass(frozen=True, slots=True)
class PermissionRule:
    id: str
    effect: RuleEffect
    reason: str
    tools: tuple[str, ...] = ()
    paths: tuple[str, ...] = ()
    commands: tuple[str, ...] = ()
    modes: tuple[PermissionMode, ...] = ()
    enabled: bool = True

    def matches(
        self,
        *,
        tool_name: str,
        relative_paths: tuple[str, ...] = (),
        command: str | None = None,
        mode: PermissionMode,
    ) -> bool:
        if not self.enabled:
            return False
        if self.modes and mode not in self.modes:
            return False
        if self.tools and not _any_match(tool_name, self.tools):
            return False
        if self.paths:
            if not relative_paths:
                return False
            if not any(_any_match(path, self.paths) for path in relative_paths):
                return False
        if self.commands:
            if command is None:
                return False
            if not _any_match(command, self.commands):
                return False
        return True


@dataclass(frozen=True, slots=True)
class PermissionRuleSet:
    source: str
    rules: tuple[PermissionRule, ...] = ()

    def first_match(
        self,
        *,
        tool_name: str,
        relative_paths: tuple[str, ...],
        command: str | None,
        mode: PermissionMode,
    ) -> PermissionRule | None:
        for rule in self.rules:
            if rule.matches(
                tool_name=tool_name,
                relative_paths=relative_paths,
                command=command,
                mode=mode,
            ):
                return rule
        return None


@dataclass(frozen=True, slots=True)
class PermissionRuleEngine:
    session: PermissionRuleSet = PermissionRuleSet("session")
    user: PermissionRuleSet = PermissionRuleSet("user")
    project: PermissionRuleSet = PermissionRuleSet("project")
    local: PermissionRuleSet = PermissionRuleSet("local")

    def first_match(
        self,
        *,
        tool_name: str,
        relative_paths: tuple[str, ...] = (),
        command: str | None = None,
        mode: PermissionMode,
    ) -> tuple[str, PermissionRule] | None:
        for layer, ruleset in (
            ("session", self.session),
            ("project", self.project),
            ("user", self.user),
            ("local", self.local),
        ):
            rule = ruleset.first_match(
                tool_name=tool_name,
                relative_paths=relative_paths,
                command=command,
                mode=mode,
            )
            if rule is not None:
                return layer, rule
        return None

    @classmethod
    def empty(cls) -> "PermissionRuleEngine":
        return cls()


def parse_rule(raw: dict[str, Any], *, source: str, known_tools: set[str]) -> PermissionRule:
    allowed_fields = {
        "id",
        "effect",
        "tools",
        "paths",
        "commands",
        "modes",
        "reason",
        "enabled",
    }
    unknown = sorted(set(raw) - allowed_fields)
    if unknown:
        raise PermissionRuleError(f"{source}: unknown rule field: {unknown[0]}")
    rule_id = _require_string(raw, "id", source)
    effect = _parse_effect(_require_string(raw, "effect", source), source)
    reason = _require_string(raw, "reason", source)
    tools = _optional_strings(raw, "tools", source)
    paths = tuple(_normalize_glob_path(value) for value in _optional_strings(raw, "paths", source))
    commands = _optional_strings(raw, "commands", source)
    modes = tuple(_parse_mode(value, source) for value in _optional_strings(raw, "modes", source))
    enabled = raw.get("enabled", True)
    if not isinstance(enabled, bool):
        raise PermissionRuleError(f"{source}: enabled must be a boolean")
    if not (tools or paths or commands):
        raise PermissionRuleError(f"{source}: rule {rule_id!r} has no match conditions")
    for tool in tools:
        literal = not any(ch in tool for ch in "*?[")
        if literal and tool not in known_tools:
            raise PermissionRuleError(f"{source}: unknown tool in rule {rule_id!r}: {tool}")
    return PermissionRule(
        id=rule_id,
        effect=effect,
        reason=reason,
        tools=tools,
        paths=paths,
        commands=commands,
        modes=modes,
        enabled=enabled,
    )


def _any_match(value: str, patterns: tuple[str, ...]) -> bool:
    normalized = _normalize_glob_path(value)
    return any(fnmatch.fnmatchcase(normalized, pattern) for pattern in patterns)


def _normalize_glob_path(value: str) -> str:
    return value.replace("\\", "/")


def _require_string(raw: dict[str, Any], field: str, source: str) -> str:
    value = raw.get(field)
    if not isinstance(value, str) or not value.strip():
        raise PermissionRuleError(f"{source}: {field} must be a non-empty string")
    return value


def _optional_strings(raw: dict[str, Any], field: str, source: str) -> tuple[str, ...]:
    if field not in raw:
        return ()
    value = raw[field]
    if not isinstance(value, list):
        raise PermissionRuleError(f"{source}: {field} must be a list of strings")
    strings: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item:
            raise PermissionRuleError(f"{source}: {field} entries must be non-empty strings")
        strings.append(item)
    return tuple(strings)


def _parse_effect(value: str, source: str) -> RuleEffect:
    try:
        return RuleEffect(value)
    except ValueError as exc:
        raise PermissionRuleError(f"{source}: unknown rule effect: {value}") from exc


def _parse_mode(value: str, source: str) -> PermissionMode:
    try:
        return PermissionMode(value)
    except ValueError as exc:
        raise PermissionRuleError(f"{source}: unknown permission mode: {value}") from exc
