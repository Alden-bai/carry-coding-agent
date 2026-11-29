"""Agent loop configuration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, cast

from llm_cli.errors import ConfigError
from llm_cli.permissions.models import PermissionMode

AgentMode = Literal[
    "default",
    "accept_edits",
    "plan",
    "bypass_permissions",
    "locked",
    "guarded",
    "normal",
    "trusted",
    "yolo",
]
ToolConcurrency = Literal["safe", "serial"]

VALID_AGENT_MODES: frozenset[str] = frozenset(mode.value for mode in PermissionMode)


@dataclass(frozen=True, slots=True)
class AgentConfig:
    """Validated configuration for the ReAct agent loop."""

    enabled: bool = True
    max_iterations: int = 20
    max_consecutive_errors: int = 3
    max_parallel_tools: int = 4
    default_mode: AgentMode = "default"
    permission_rules_user: str | None = None
    permission_rules_project: str | None = None
    permission_rules_local: str | None = None

    def __post_init__(self) -> None:
        if self.max_iterations < 1:
            raise ConfigError("LLM_AGENT_MAX_ITERATIONS must be at least 1.")
        if self.max_consecutive_errors < 1:
            raise ConfigError("LLM_AGENT_MAX_CONSECUTIVE_ERRORS must be at least 1.")
        if self.max_parallel_tools < 1:
            raise ConfigError("LLM_AGENT_MAX_PARALLEL_TOOLS must be at least 1.")
        try:
            normalized = PermissionMode(self.default_mode).value
        except ValueError as exc:
            raise ConfigError(
                "LLM_PERMISSION_MODE must be one of: " + ", ".join(sorted(VALID_AGENT_MODES)) + "."
            ) from exc
        object.__setattr__(self, "default_mode", cast(AgentMode, normalized))
