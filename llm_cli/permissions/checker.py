"""Centralized permission checker for local tool calls."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from llm_cli.permissions.dangerous_commands import DangerousCommandDetector, normalize_command
from llm_cli.permissions.models import (
    AuthorizedToolCall,
    PermissionCheck,
    PermissionDecision,
    PermissionMode,
    PermissionReasonCode,
    PermissionRequest,
    PermissionResult,
    RuleEffect,
)
from llm_cli.permissions.modes import mode_default_decision, mode_reason
from llm_cli.permissions.path_sandbox import (
    InvalidPathError,
    PathSandbox,
    PathSandboxError,
    SymlinkEscapeError,
)
from llm_cli.permissions.rules import PermissionRule, PermissionRuleEngine, PermissionRuleSet
from llm_cli.permissions.sensitive_paths import is_sensitive_path, sensitive_bash_access
from llm_cli.tools.registry import ToolRegistry
from llm_cli.tools.validation import validate_arguments

logger = logging.getLogger(__name__)


class PermissionChecker:
    """Single authorization entry point before any local tool execution."""

    def __init__(
        self,
        *,
        registry: ToolRegistry,
        workspace_root: str,
        mode: PermissionMode = PermissionMode.DEFAULT,
        rules: PermissionRuleEngine | None = None,
        dangerous_commands: DangerousCommandDetector | None = None,
        path_sandbox: PathSandbox | None = None,
    ) -> None:
        self._registry = registry
        self._mode = mode
        self._rules = rules or PermissionRuleEngine.empty()
        self._session_rules: list[PermissionRule] = []
        self._dangerous_commands = dangerous_commands or DangerousCommandDetector()
        self._path_sandbox = path_sandbox or PathSandbox(workspace_root)

    @property
    def mode(self) -> PermissionMode:
        return self._mode

    def with_mode(self, mode: PermissionMode) -> "PermissionChecker":
        checker = PermissionChecker(
            registry=self._registry,
            workspace_root=str(self._path_sandbox.workspace_root),
            mode=mode,
            rules=self._rules,
            dangerous_commands=self._dangerous_commands,
            path_sandbox=self._path_sandbox,
        )
        checker._session_rules = self._session_rules  # noqa: SLF001
        return checker

    def allow_for_session(self, checked: PermissionCheck) -> None:
        """Remember one precise ASK approval for the current process only."""
        normalized = checked.normalized_arguments or checked.request.arguments
        command = None
        paths = tuple(checked.authorized_call.relative_paths) if checked.authorized_call else ()
        if not paths:
            paths = tuple(
                detail.removeprefix("path=")
                for detail in checked.result.details
                if detail.startswith("path=")
            )
        if checked.request.tool_name == "bash":
            command = normalize_command(str(normalized.get("command", "")))
        rule = PermissionRule(
            id=f"session-{checked.request.request_id}",
            effect=RuleEffect.ALLOW,
            tools=(checked.request.tool_name,),
            paths=paths,
            commands=(command,) if command else (),
            modes=(checked.request.mode,),
            reason="Allowed by the user for this session.",
        )
        self._session_rules.append(rule)

    def check_tool_call(
        self,
        call_id: str,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> PermissionCheck:
        workspace = str(getattr(self._path_sandbox, "workspace_root", ""))
        request = PermissionRequest(
            request_id=str(uuid.uuid4()),
            tool_call_id=call_id,
            tool_name=tool_name,
            arguments=dict(arguments),
            workspace=workspace,
            mode=self._mode,
        )
        try:
            return self._check(request)
        except Exception as exc:  # pragma: no cover - fail-closed guard
            logger.exception("Permission check failed closed")
            return PermissionCheck(
                request=request,
                result=PermissionResult(
                    decision=PermissionDecision.DENY,
                    reason_code=PermissionReasonCode.PERMISSION_INTERNAL_ERROR.value,
                    reason=f"Permission system failed closed: {type(exc).__name__}",
                    risk_level="high",
                    trace=("internal_error",),
                ),
            )

    def _check(self, request: PermissionRequest) -> PermissionCheck:
        trace: list[str] = []
        if not self._registry.is_registered(request.tool_name):
            return _denied(
                request,
                PermissionReasonCode.TOOL_NOT_FOUND,
                f"Tool not found: {request.tool_name}",
                trace=("tool:missing",),
            )
        if not self._registry.is_enabled(request.tool_name):
            return _denied(
                request,
                PermissionReasonCode.TOOL_DISABLED,
                f"Tool is disabled: {request.tool_name}",
                trace=("tool:disabled",),
            )
        tool = self._registry.get(request.tool_name)
        try:
            validate_arguments(tool.input_schema, request.arguments)
        except Exception as exc:
            return _denied(
                request,
                PermissionReasonCode.INVALID_TOOL_ARGUMENTS,
                str(exc),
                trace=("schema:fail",),
            )
        trace.append("schema:pass")

        normalized_arguments = dict(request.arguments)
        relative_paths: list[str] = []
        for argument_name in tool.path_arguments:
            if argument_name not in normalized_arguments:
                continue
            create_target = bool(tool.mutates_filesystem and argument_name == "path")
            try:
                sandboxed = (
                    self._path_sandbox.resolve_target(normalized_arguments[argument_name])
                    if create_target
                    else self._path_sandbox.resolve_existing(normalized_arguments[argument_name])
                )
            except SymlinkEscapeError as exc:
                return _denied(
                    request,
                    PermissionReasonCode.SYMLINK_ESCAPE_BLOCKED,
                    str(exc),
                    risk_level="high",
                    trace=(*trace, "path:symlink_escape"),
                )
            except PathSandboxError as exc:
                reason_code = (
                    PermissionReasonCode.INVALID_TOOL_ARGUMENTS
                    if isinstance(exc, InvalidPathError)
                    else PermissionReasonCode.PATH_OUTSIDE_WORKSPACE
                )
                return _denied(
                    request,
                    reason_code,
                    str(exc),
                    risk_level="high",
                    trace=(*trace, "path:deny"),
                )
            normalized_arguments[argument_name] = str(sandboxed.path)
            relative_paths.append(sandboxed.relative_path)
            if is_sensitive_path(sandboxed.relative_path):
                return _denied(
                    request,
                    PermissionReasonCode.SENSITIVE_PATH_BLOCKED,
                    "Access to a protected sensitive file was blocked.",
                    risk_level="critical",
                    trace=(*trace, "sensitive_path:deny"),
                )
        trace.append("path:pass")

        command = None
        if tool.executes_commands:
            command = normalize_command(str(normalized_arguments.get("command", "")))
            match = self._dangerous_commands.detect(command)
            if match is not None:
                return _denied(
                    request,
                    PermissionReasonCode.DANGEROUS_COMMAND_BLOCKED,
                    match.description,
                    risk_level="critical",
                    details=(
                        f"pattern_id={match.pattern_id}",
                        f"fragment={match.command_fragment}",
                    ),
                    trace=(*trace, "dangerous:deny"),
                )
            sensitive_fragment = sensitive_bash_access(command)
            if sensitive_fragment is not None:
                return _denied(
                    request,
                    PermissionReasonCode.SENSITIVE_PATH_BLOCKED,
                    "Access to a protected sensitive file was blocked.",
                    risk_level="critical",
                    details=(f"fragment={sensitive_fragment}",),
                    trace=(*trace, "sensitive_bash:deny"),
                )
        trace.append("dangerous:pass")

        rules = PermissionRuleEngine(
            session=PermissionRuleSet("session", tuple(self._session_rules)),
            project=self._rules.project,
            user=self._rules.user,
            local=self._rules.local,
        )
        matched = rules.first_match(
            tool_name=request.tool_name,
            relative_paths=tuple(relative_paths),
            command=command,
            mode=request.mode,
        )
        if matched is not None:
            layer, rule = matched
            decision = _decision_from_rule(rule.effect)
            result = PermissionResult(
                decision=decision,
                reason_code=(
                    PermissionReasonCode.PERMISSION_RULE_DENIED.value
                    if decision == PermissionDecision.DENY
                    else (
                        PermissionReasonCode.PERMISSION_CONFIRMATION_REQUIRED.value
                        if decision == PermissionDecision.ASK
                        else PermissionReasonCode.ALLOWED_BY_RULE.value
                    )
                ),
                reason=rule.reason,
                matched_rule_id=rule.id,
                risk_level=tool.default_risk,
                details=(f"rule_layer={layer}", *(f"path={path}" for path in relative_paths)),
                trace=(*trace, f"rules:{layer}:{rule.id}"),
            )
            return _check_from_result(request, result, normalized_arguments, tuple(relative_paths))

        mode_decision = mode_default_decision(tool, request.mode)
        if mode_decision == PermissionDecision.DENY:
            return _denied(
                request,
                PermissionReasonCode.TOOL_NOT_ALLOWED_IN_MODE,
                "This tool is not available in Plan mode."
                if request.mode == PermissionMode.PLAN
                else mode_reason(tool, request.mode, mode_decision),
                risk_level=tool.default_risk,
                trace=(*trace, "rules:no_match", "mode:deny"),
            )

        result = PermissionResult(
            decision=mode_decision,
            reason_code=(
                PermissionReasonCode.MODE_REQUIRES_CONFIRMATION.value
                if mode_decision == PermissionDecision.ASK
                else PermissionReasonCode.ALLOWED_BY_MODE.value
            ),
            reason=mode_reason(tool, request.mode, mode_decision),
            risk_level=tool.default_risk,
            details=tuple(f"path={path}" for path in relative_paths),
            trace=(*trace, "rules:no_match", f"default:{mode_decision.value}"),
        )
        return _check_from_result(request, result, normalized_arguments, tuple(relative_paths))


def _check_from_result(
    request: PermissionRequest,
    result: PermissionResult,
    normalized_arguments: dict[str, Any],
    relative_paths: tuple[str, ...],
) -> PermissionCheck:
    authorized = None
    if result.decision == PermissionDecision.ALLOW:
        authorized = AuthorizedToolCall(
            call_id=request.tool_call_id,
            name=request.tool_name,
            arguments=normalized_arguments,
            result=result,
            relative_paths=relative_paths,
        )
    return PermissionCheck(
        request=request,
        result=result,
        authorized_call=authorized,
        normalized_arguments=normalized_arguments,
    )


def _denied(
    request: PermissionRequest,
    code: PermissionReasonCode,
    reason: str,
    *,
    risk_level: str = "high",
    details: tuple[str, ...] = (),
    trace: tuple[str, ...] = (),
) -> PermissionCheck:
    result = PermissionResult(
        decision=PermissionDecision.DENY,
        reason_code=code.value,
        reason=reason,
        risk_level=risk_level,
        details=details,
        trace=trace,
    )
    return _check_from_result(request, result, dict(request.arguments), ())


def _decision_from_rule(effect: RuleEffect) -> PermissionDecision:
    if effect == RuleEffect.ALLOW:
        return PermissionDecision.ALLOW
    if effect == RuleEffect.ASK:
        return PermissionDecision.ASK
    return PermissionDecision.DENY
