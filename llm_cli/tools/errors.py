"""Tool error codes."""

from __future__ import annotations

from enum import StrEnum


class ToolErrorCode(StrEnum):
    INVALID_ARGUMENTS = "invalid_arguments"
    TOOL_NOT_FOUND = "tool_not_found"
    TOOL_DISABLED = "tool_disabled"
    TOOL_NOT_ALLOWED_IN_MODE = "tool_not_allowed_in_mode"
    PATH_OUTSIDE_WORKSPACE = "path_outside_workspace"
    FILE_NOT_FOUND = "file_not_found"
    FILE_EXISTS = "file_exists"
    MULTIPLE_MATCHES = "multiple_matches"
    NO_MATCH = "no_match"
    INVALID_REGEX = "invalid_regex"
    COMMAND_TIMEOUT = "command_timeout"
    COMMAND_FAILED = "command_failed"
    OUTPUT_TRUNCATED = "output_truncated"
    INTERNAL_ERROR = "internal_error"


class ToolValidationError(ValueError):
    """Raised when tool arguments do not match the input schema."""

    def __init__(self, message: str, *, code: ToolErrorCode = ToolErrorCode.INVALID_ARGUMENTS):
        super().__init__(message)
        self.code = code
