"""Permission system data models."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class PermissionDecision(StrEnum):
    ALLOW = "allow"
    ASK = "ask"
    DENY = "deny"


class PermissionMode(StrEnum):
    DEFAULT = "default"
    ACCEPT_EDITS = "accept_edits"
    PLAN = "plan"
    BYPASS_PERMISSIONS = "bypass_permissions"

    @classmethod
    def _missing_(cls, value: object) -> "PermissionMode | None":
        if not isinstance(value, str):
            return None
        normalized = value.strip().lower().replace("-", "_")
        aliases = {
            "default": cls.DEFAULT,
            "accept_edits": cls.ACCEPT_EDITS,
            "plan": cls.PLAN,
            "bypass_permissions": cls.BYPASS_PERMISSIONS,
            "guarded": cls.DEFAULT,
            "normal": cls.ACCEPT_EDITS,
            "trusted": cls.BYPASS_PERMISSIONS,
            "yolo": cls.BYPASS_PERMISSIONS,
            "locked": cls.PLAN,
        }
        return aliases.get(normalized)


class RuleEffect(StrEnum):
    ALLOW = "allow"
    ASK = "ask"
    DENY = "deny"


class PermissionReasonCode(StrEnum):
    ALLOWED_BY_MODE = "allowed_by_mode"
    ALLOWED_BY_RULE = "allowed_by_rule"
    DANGEROUS_COMMAND_BLOCKED = "dangerous_command_blocked"
    INVALID_TOOL_ARGUMENTS = "invalid_tool_arguments"
    MODE_REQUIRES_CONFIRMATION = "mode_requires_confirmation"
    PATH_OUTSIDE_WORKSPACE = "path_outside_workspace"
    PERMISSION_CONFIRMATION_REQUIRED = "permission_confirmation_required"
    PERMISSION_INTERNAL_ERROR = "permission_internal_error"
    PERMISSION_RULE_DENIED = "permission_rule_denied"
    SENSITIVE_PATH_BLOCKED = "sensitive_path_blocked"
    SYMLINK_ESCAPE_BLOCKED = "symlink_escape_blocked"
    TOOL_DISABLED = "tool_disabled"
    TOOL_NOT_ALLOWED_IN_MODE = "tool_not_allowed_in_mode"
    TOOL_NOT_FOUND = "tool_not_found"
    USER_DENIED = "user_denied"


@dataclass(frozen=True, slots=True)
class PermissionRequest:
    request_id: str
    tool_call_id: str
    tool_name: str
    arguments: dict[str, Any]
    workspace: str
    mode: PermissionMode


@dataclass(frozen=True, slots=True)
class PermissionResponse:
    request_id: str
    allowed: bool
    remember_for_session: bool = False


@dataclass(frozen=True, slots=True)
class DangerousCommandMatch:
    pattern_id: str
    reason_code: str
    description: str
    command_fragment: str


@dataclass(frozen=True, slots=True)
class PermissionResult:
    decision: PermissionDecision
    reason_code: str
    reason: str
    matched_rule_id: str | None = None
    risk_level: str = "low"
    details: tuple[str, ...] = ()
    trace: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class AuthorizedToolCall:
    call_id: str
    name: str
    arguments: dict[str, Any]
    result: PermissionResult
    relative_paths: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PermissionCheck:
    request: PermissionRequest
    result: PermissionResult
    authorized_call: AuthorizedToolCall | None = None
    normalized_arguments: dict[str, Any] = field(default_factory=dict)
