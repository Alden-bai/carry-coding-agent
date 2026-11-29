"""Configuration loading and validation.

Reads settings from environment variables, validates them,
and returns a validated Settings object.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from llm_cli.agent_config import AgentConfig, AgentMode
from llm_cli.errors import ConfigError
from llm_cli.permissions.loader import PermissionRulePaths, default_rule_paths
from llm_cli.permissions.models import PermissionMode
from llm_cli.prompts import DEFAULT_SYSTEM_PROMPT


def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


def _parse_float_env(key: str, default: str) -> float:
    raw = _env(key, default)
    try:
        return float(raw)
    except ValueError as exc:
        raise ConfigError(f"{key} must be a number, got {raw!r}") from exc


def _parse_int_env(key: str, default: str) -> int:
    raw = _env(key, default)
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"{key} must be an integer, got {raw!r}") from exc


def _parse_bool_env(key: str, default: str) -> bool:
    raw = _env(key, default).lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"{key} must be a boolean value, got {raw!r}")


def _parse_csv_env(key: str) -> tuple[str, ...]:
    raw = _env(key, "")
    if not raw:
        return ()
    return tuple(part.strip() for part in raw.split(",") if part.strip())


@dataclass(frozen=True)
class Settings:
    """Validated application settings loaded from environment variables."""

    api_key: str
    model: str
    base_url: str = "https://api.openai.com/v1"
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    temperature: float = 0.7
    timeout_seconds: float = 60.0
    max_retries: int = 2
    max_context_messages: int = 40
    tools_enabled: bool = True
    workspace_root: str = "."
    tool_max_output_chars: int = 20_000
    tool_bash_timeout_seconds: float = 30.0
    disabled_tools: tuple[str, ...] = ()
    agent: AgentConfig = AgentConfig()
    permission_rule_paths: PermissionRulePaths | None = None
    compaction_threshold_tokens: int = 32_000

    def __post_init__(self) -> None:
        # Validate api_key (must be non-empty)
        if not self.api_key:
            raise ConfigError(
                "LLM_API_KEY is required but not set.\n"
                "Set it via environment variable or .env file:\n"
                '  export LLM_API_KEY="sk-..."'
            )

        # Validate model
        if not self.model:
            raise ConfigError(
                "LLM_MODEL is required but not set.\n"
                "Set it via environment variable or .env file:\n"
                '  export LLM_MODEL="gpt-4.1-mini"'
            )

        # Validate temperature
        if not (0.0 <= self.temperature <= 2.0):
            raise ConfigError(
                f"LLM_TEMPERATURE must be between 0.0 and 2.0, got {self.temperature}"
            )

        # Validate timeout
        if self.timeout_seconds <= 0:
            raise ConfigError(f"LLM_TIMEOUT_SECONDS must be positive, got {self.timeout_seconds}")

        # Validate retries
        if self.max_retries < 0:
            raise ConfigError(f"LLM_MAX_RETRIES must be non-negative, got {self.max_retries}")

        if self.compaction_threshold_tokens < 0:
            raise ConfigError("LLM_COMPACTION_THRESHOLD_TOKENS must be non-negative")

        # Validate max context messages
        if self.max_context_messages < 1:
            raise ConfigError(
                f"LLM_MAX_CONTEXT_MESSAGES must be at least 1, got {self.max_context_messages}"
            )

        if self.tool_max_output_chars < 1:
            raise ConfigError(
                f"LLM_TOOL_MAX_OUTPUT_CHARS must be positive, got {self.tool_max_output_chars}"
            )
        if not (0.1 <= self.tool_bash_timeout_seconds <= 120):
            raise ConfigError(
                "LLM_TOOL_BASH_TIMEOUT_SECONDS must be between 0.1 and 120, "
                f"got {self.tool_bash_timeout_seconds}"
            )

    @property
    def resolved_workspace_root(self) -> Path:
        return Path(self.workspace_root).expanduser().resolve()

    @property
    def resolved_permission_rule_paths(self) -> PermissionRulePaths:
        return self.permission_rule_paths or default_rule_paths(self.resolved_workspace_root)

    @property
    def safe_base_url(self) -> str:
        """Return base_url safe for display (no authentication info)."""
        return self.base_url.rstrip("/")

    def __repr__(self) -> str:
        return (
            f"Settings(model={self.model!r}, base_url={self.safe_base_url!r}, "
            f"temperature={self.temperature}, timeout={self.timeout_seconds}s, "
            f"max_retries={self.max_retries}, max_context={self.max_context_messages}, "
            f"tools_enabled={self.tools_enabled}, permission_mode={self.agent.default_mode!r})"
        )


def load_settings(*, load_dotenv_file: bool = True) -> Settings:
    """Load and validate settings from environment variables.

    Optionally reads .env file if python-dotenv is installed.
    """
    # Attempt to load .env if python-dotenv is available
    dotenv_enabled = _env("LLM_LOAD_DOTENV", "1").lower() not in {"0", "false", "no"}
    if load_dotenv_file and dotenv_enabled:
        try:
            from dotenv import load_dotenv  # type: ignore[import-untyped]

            load_dotenv()
        except ImportError:
            pass

    # Normalize base URL: strip trailing slash
    base_url = _env("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    if not base_url:
        base_url = "https://api.openai.com/v1"

    workspace_root = _env("LLM_WORKSPACE_ROOT", ".")
    permission_mode = _resolve_permission_mode()
    workspace = Path(workspace_root).expanduser().resolve()
    rule_paths = PermissionRulePaths(
        user=Path(
            _env("LLM_PERMISSION_RULES_USER", "~/.config/llm-cli/permissions.toml")
        ).expanduser(),
        project=Path(
            _env(
                "LLM_PERMISSION_RULES_PROJECT",
                str(workspace / ".mewcode" / "permissions.toml"),
            )
        ).expanduser(),
        local=Path(
            _env(
                "LLM_PERMISSION_RULES_LOCAL",
                str(workspace / ".mewcode" / "permissions.local.toml"),
            )
        ).expanduser(),
    )

    return Settings(
        api_key=_env("LLM_API_KEY"),
        model=_env("LLM_MODEL"),
        base_url=base_url,
        system_prompt=_env("LLM_SYSTEM_PROMPT", DEFAULT_SYSTEM_PROMPT),
        temperature=_parse_float_env("LLM_TEMPERATURE", "0.7"),
        timeout_seconds=_parse_float_env("LLM_TIMEOUT_SECONDS", "60"),
        max_retries=_parse_int_env("LLM_MAX_RETRIES", "2"),
        compaction_threshold_tokens=_parse_int_env("LLM_COMPACTION_THRESHOLD_TOKENS", "32000"),
        max_context_messages=_parse_int_env("LLM_MAX_CONTEXT_MESSAGES", "40"),
        tools_enabled=_parse_bool_env("LLM_TOOLS_ENABLED", "1"),
        workspace_root=workspace_root,
        tool_max_output_chars=_parse_int_env("LLM_TOOL_MAX_OUTPUT_CHARS", "20000"),
        tool_bash_timeout_seconds=_parse_float_env("LLM_TOOL_BASH_TIMEOUT_SECONDS", "30"),
        disabled_tools=_parse_csv_env("LLM_DISABLED_TOOLS"),
        agent=AgentConfig(
            enabled=_parse_bool_env("LLM_AGENT_ENABLED", "1"),
            max_iterations=_parse_int_env("LLM_AGENT_MAX_ITERATIONS", "20"),
            max_consecutive_errors=_parse_int_env("LLM_AGENT_MAX_CONSECUTIVE_ERRORS", "3"),
            max_parallel_tools=_parse_int_env("LLM_AGENT_MAX_PARALLEL_TOOLS", "4"),
            default_mode=cast(AgentMode, permission_mode.value),
            permission_rules_user=str(rule_paths.user),
            permission_rules_project=str(rule_paths.project),
            permission_rules_local=str(rule_paths.local),
        ),
        permission_rule_paths=rule_paths,
    )


def _resolve_permission_mode() -> PermissionMode:
    new_raw = _env("LLM_PERMISSION_MODE", "")
    old_raw = _env("LLM_AGENT_DEFAULT_MODE", "")
    if new_raw:
        try:
            new_mode = PermissionMode(new_raw.lower().replace("-", "_"))
        except ValueError as exc:
            raise ConfigError(
                "LLM_PERMISSION_MODE must be one of: "
                + ", ".join(mode.value for mode in PermissionMode)
                + " (aliases: guarded, normal, trusted, locked, yolo)"
            ) from exc
        if old_raw:
            try:
                old_mode = PermissionMode(old_raw.lower().replace("-", "_"))
            except ValueError as exc:
                raise ConfigError(
                    "LLM_AGENT_DEFAULT_MODE only supports plan, normal, guarded, trusted, "
                    "locked, or yolo as legacy values."
                ) from exc
            if old_mode != new_mode:
                raise ConfigError(
                    "LLM_PERMISSION_MODE conflicts with legacy LLM_AGENT_DEFAULT_MODE. "
                    "Set only one mode value."
                )
        return new_mode
    if old_raw:
        try:
            return PermissionMode(old_raw.lower().replace("-", "_"))
        except ValueError as exc:
            raise ConfigError(
                "LLM_AGENT_DEFAULT_MODE only supports plan, normal, guarded, trusted, "
                "locked, or yolo as legacy values."
            ) from exc
    return PermissionMode.DEFAULT
