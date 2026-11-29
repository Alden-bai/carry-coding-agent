"""Base interface for local tools."""

from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import Any

from llm_cli.agent_config import AgentMode, ToolConcurrency
from llm_cli.tools.errors import ToolErrorCode, ToolValidationError
from llm_cli.tools.result import ToolResult
from llm_cli.tools.validation import error_metadata, validate_arguments

logger = logging.getLogger(__name__)


class BaseTool(ABC):
    """Common synchronous tool interface with validation and error wrapping."""

    name: str
    description: str
    input_schema: Mapping[str, Any]
    concurrency: ToolConcurrency = "serial"
    allowed_modes: frozenset[AgentMode] = frozenset({"normal"})
    path_arguments: tuple[str, ...] = ()
    mutates_filesystem: bool = False
    executes_commands: bool = False
    default_risk: str = "low"
    source: str = "builtin"
    source_name: str | None = None
    remote_tool_name: str | None = None
    external_side_effects: bool = False

    def execute(self, arguments: Mapping[str, Any]) -> ToolResult:
        start = time.monotonic()
        try:
            validate_arguments(self.input_schema, arguments)
            result = self._execute(arguments)
        except ToolValidationError as exc:
            return ToolResult.fail(
                self.name,
                str(exc),
                duration_ms=_duration_ms(start),
                metadata=error_metadata(exc.code),
            )
        except Exception as exc:  # pragma: no cover - defensive guard
            logger.exception("Unhandled tool exception in %s", self.name)
            return ToolResult.fail(
                self.name,
                f"Tool failed with an internal error: {type(exc).__name__}",
                duration_ms=_duration_ms(start),
                metadata=error_metadata(ToolErrorCode.INTERNAL_ERROR),
            )

        if result.duration_ms is None:
            result.duration_ms = _duration_ms(start)
        return result

    @abstractmethod
    def _execute(self, arguments: Mapping[str, Any]) -> ToolResult:
        """Run the concrete tool after schema validation."""


def _duration_ms(start: float) -> int:
    return int((time.monotonic() - start) * 1000)
