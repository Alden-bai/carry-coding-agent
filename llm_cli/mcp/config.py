"""MCP server configuration parsing and redaction."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urlparse

from llm_cli.mcp.errors import MCPConfigError

MCPTransportKind = Literal["stdio", "streamable_http"]
_VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_KNOWN_FIELDS = {
    "name",
    "transport",
    "enabled",
    "required",
    "command",
    "args",
    "url",
    "env",
    "headers",
    "startup_timeout_seconds",
    "request_timeout_seconds",
}
_SENSITIVE_KEYS = ("authorization", "api_key", "token", "secret", "password", "private_key")


@dataclass(frozen=True, slots=True)
class MCPServerConfig:
    name: str
    transport: MCPTransportKind
    enabled: bool = True
    required: bool = False
    command: str | None = None
    args: tuple[str, ...] = ()
    url: str | None = None
    env: Mapping[str, str] = field(default_factory=dict, repr=False)
    headers: Mapping[str, str] = field(default_factory=dict, repr=False)
    startup_timeout_seconds: float = 30.0
    request_timeout_seconds: float = 60.0
    source: str = ""

    def __post_init__(self) -> None:
        _validate_name(self.name)
        if self.transport not in ("stdio", "streamable_http"):
            raise MCPConfigError(f"{self.name}: unknown MCP transport {self.transport!r}")
        if self.startup_timeout_seconds <= 0 or self.request_timeout_seconds <= 0:
            raise MCPConfigError(f"{self.name}: timeouts must be positive")
        if self.transport == "stdio":
            if not self.command:
                raise MCPConfigError(f"{self.name}: stdio transport requires command")
            if self.url:
                raise MCPConfigError(f"{self.name}: command and url are mutually exclusive")
        if self.transport == "streamable_http":
            if not self.url:
                raise MCPConfigError(f"{self.name}: streamable_http transport requires url")
            if self.command:
                raise MCPConfigError(f"{self.name}: command and url are mutually exclusive")
            scheme = urlparse(self.url).scheme.lower()
            if scheme not in {"http", "https"}:
                raise MCPConfigError(f"{self.name}: HTTP URL must use http or https")

    def __repr__(self) -> str:
        return (
            "MCPServerConfig("
            f"name={self.name!r}, transport={self.transport!r}, enabled={self.enabled!r}, "
            f"required={self.required!r}, command={self.command!r}, args={self.args!r}, "
            f"url={self.url!r}, env={redact_mapping(self.env)!r}, "
            f"headers={redact_mapping(self.headers)!r}, "
            f"startup_timeout_seconds={self.startup_timeout_seconds!r}, "
            f"request_timeout_seconds={self.request_timeout_seconds!r}, source={self.source!r})"
        )


def parse_server_config(
    raw: Mapping[str, Any],
    *,
    source: str,
    environ: Mapping[str, str] | None = None,
) -> MCPServerConfig:
    unknown = set(raw) - _KNOWN_FIELDS
    if unknown:
        raise MCPConfigError(f"{source}: unknown MCP server field(s): {', '.join(sorted(unknown))}")
    name = raw.get("name")
    if not isinstance(name, str):
        raise MCPConfigError(f"{source}: MCP server name is required")
    transport = raw.get("transport")
    if not isinstance(transport, str):
        raise MCPConfigError(f"{name}: transport is required")
    enabled = _bool(raw.get("enabled", True), f"{name}.enabled")
    required = _bool(raw.get("required", False), f"{name}.required")
    command = _optional_str(raw.get("command"), f"{name}.command")
    args = _args(raw.get("args", []), f"{name}.args")
    url = _optional_str(raw.get("url"), f"{name}.url")
    env = _mapping(raw.get("env", {}), f"{name}.env")
    headers = _mapping(raw.get("headers", {}), f"{name}.headers")
    environment = os.environ if environ is None else environ
    expanded_env = expand_mapping(env, environment, context=f"{name}.env") if enabled else env
    expanded_headers = (
        expand_mapping(headers, environment, context=f"{name}.headers") if enabled else headers
    )
    return MCPServerConfig(
        name=name,
        transport=transport,  # type: ignore[arg-type]
        enabled=enabled,
        required=required,
        command=command,
        args=args,
        url=url,
        env=expanded_env,
        headers=expanded_headers,
        startup_timeout_seconds=_positive_float(
            raw.get("startup_timeout_seconds", 30), f"{name}.startup_timeout_seconds"
        ),
        request_timeout_seconds=_positive_float(
            raw.get("request_timeout_seconds", 60), f"{name}.request_timeout_seconds"
        ),
        source=source,
    )


def expand_mapping(
    values: Mapping[str, str],
    environ: Mapping[str, str],
    *,
    context: str,
) -> dict[str, str]:
    expanded: dict[str, str] = {}
    for key, value in values.items():

        def replace(match: re.Match[str]) -> str:
            var = match.group(1)
            if var not in environ:
                raise MCPConfigError(f"{context}: missing environment variable {var}")
            return environ[var]

        expanded[key] = _VAR_RE.sub(replace, value)
    return expanded


def redact_mapping(values: Mapping[str, str]) -> dict[str, str]:
    return {key: "[REDACTED]" if key_is_sensitive(key) else value for key, value in values.items()}


def key_is_sensitive(key: str) -> bool:
    lowered = key.lower()
    return any(marker in lowered for marker in _SENSITIVE_KEYS)


def _validate_name(name: str) -> None:
    if not name.strip():
        raise MCPConfigError("MCP server name cannot be empty")


def _bool(value: object, context: str) -> bool:
    if not isinstance(value, bool):
        raise MCPConfigError(f"{context} must be a boolean")
    return value


def _optional_str(value: object, context: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise MCPConfigError(f"{context} must be a non-empty string")
    return value


def _args(value: object, context: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise MCPConfigError(f"{context} must be a list of strings")
    return tuple(value)


def _mapping(value: object, context: str) -> dict[str, str]:
    if value is None:
        return {}
    if not isinstance(value, dict) or not all(
        isinstance(key, str) and isinstance(item, str) for key, item in value.items()
    ):
        raise MCPConfigError(f"{context} must be a mapping of strings")
    return dict(value)


def _positive_float(value: object, context: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise MCPConfigError(f"{context} must be a positive number")
    number = float(value)
    if number <= 0:
        raise MCPConfigError(f"{context} must be positive")
    return number
