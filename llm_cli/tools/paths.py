"""Workspace-bound path resolution for local tools."""

from __future__ import annotations

from pathlib import Path

from llm_cli.permissions.path_sandbox import InvalidPathError, PathSandbox, PathSandboxError
from llm_cli.tools.errors import ToolErrorCode, ToolValidationError


class WorkspacePathResolver:
    """Resolve user paths while preventing escape from a workspace root."""

    def __init__(self, workspace_root: str | Path) -> None:
        self._sandbox = PathSandbox(workspace_root)
        self.workspace_root = self._sandbox.workspace_root

    def resolve_existing(self, user_path: str | Path) -> Path:
        try:
            return self._sandbox.resolve_existing(user_path).path
        except InvalidPathError as exc:
            code = (
                ToolErrorCode.FILE_NOT_FOUND
                if "does not exist" in str(exc)
                else ToolErrorCode.INVALID_ARGUMENTS
            )
            raise ToolValidationError(str(exc), code=code) from exc
        except PathSandboxError as exc:
            raise ToolValidationError(
                str(exc),
                code=ToolErrorCode.PATH_OUTSIDE_WORKSPACE,
            ) from exc

    def resolve_target(self, user_path: str | Path) -> Path:
        try:
            return self._sandbox.resolve_target(user_path).path
        except InvalidPathError as exc:
            raise ToolValidationError(str(exc), code=ToolErrorCode.INVALID_ARGUMENTS) from exc
        except PathSandboxError as exc:
            raise ToolValidationError(
                str(exc),
                code=ToolErrorCode.PATH_OUTSIDE_WORKSPACE,
            ) from exc

    def relative(self, path: Path) -> str:
        try:
            return self._sandbox.relative(path)
        except PathSandboxError as exc:
            raise ToolValidationError(
                str(exc),
                code=ToolErrorCode.PATH_OUTSIDE_WORKSPACE,
            ) from exc
