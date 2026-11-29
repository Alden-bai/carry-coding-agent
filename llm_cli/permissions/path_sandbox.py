"""Workspace path sandbox for permission checks and tool execution."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


class PathSandboxError(ValueError):
    reason_code = "path_outside_workspace"


class SymlinkEscapeError(PathSandboxError):
    reason_code = "symlink_escape_blocked"


class InvalidPathError(PathSandboxError):
    reason_code = "invalid_tool_arguments"


@dataclass(frozen=True, slots=True)
class SandboxedPath:
    original: str
    path: Path
    relative_path: str


class PathSandbox:
    """Resolve user paths while enforcing a fixed workspace root."""

    def __init__(self, workspace_root: str | Path) -> None:
        self.workspace_root = Path(workspace_root).expanduser().resolve(strict=True)
        if not self.workspace_root.is_dir():
            raise InvalidPathError(f"Workspace root is not a directory: {workspace_root}")

    def resolve_existing(self, user_path: str | Path) -> SandboxedPath:
        raw_path = self._join(user_path)
        try:
            resolved = raw_path.resolve(strict=True)
        except FileNotFoundError as exc:
            raise InvalidPathError(f"Path does not exist: {user_path}") from exc
        return self._sandboxed(str(user_path), resolved)

    def resolve_target(self, user_path: str | Path) -> SandboxedPath:
        raw_path = self._join(user_path)
        nearest = raw_path
        missing_parts: list[str] = []
        while not nearest.exists() and nearest != nearest.parent:
            missing_parts.append(nearest.name)
            nearest = nearest.parent
        try:
            resolved_nearest = nearest.resolve(strict=True)
        except FileNotFoundError as exc:
            raise InvalidPathError(f"Path parent does not exist: {user_path}") from exc
        self._ensure_inside(resolved_nearest, str(user_path))
        final_path = resolved_nearest
        for part in reversed(missing_parts):
            if part in {"", ".", ".."}:
                raise InvalidPathError(f"Invalid path segment in: {user_path}")
            final_path = final_path / part
        return self._sandboxed(str(user_path), final_path)

    def relative(self, path: str | Path) -> str:
        resolved = Path(path).expanduser().resolve(strict=False)
        self._ensure_inside(resolved, str(path))
        return resolved.relative_to(self.workspace_root).as_posix()

    def _join(self, user_path: str | Path) -> Path:
        raw = str(user_path)
        if raw == "":
            raise InvalidPathError("Path must not be empty.")
        if "\x00" in raw:
            raise InvalidPathError("Path must not contain NUL bytes.")
        path = Path(raw).expanduser()
        if path.is_absolute():
            return path
        return self.workspace_root / path

    def _sandboxed(self, original: str, resolved: Path) -> SandboxedPath:
        self._ensure_inside(resolved, original)
        try:
            relative = resolved.relative_to(self.workspace_root).as_posix()
        except ValueError as exc:
            raise PathSandboxError(f"Path is outside workspace: {original}") from exc
        return SandboxedPath(original=original, path=resolved, relative_path=relative)

    def _ensure_inside(self, resolved: Path, original: str) -> None:
        try:
            common = os.path.commonpath([str(self.workspace_root), str(resolved)])
        except ValueError as exc:
            raise PathSandboxError(f"Path is outside workspace: {original}") from exc
        if common != str(self.workspace_root):
            if _has_symlink_in_workspace(self.workspace_root, original):
                raise SymlinkEscapeError(f"Symlink escapes workspace: {original}")
            raise PathSandboxError(f"Path is outside workspace: {original}")


def _has_symlink_in_workspace(workspace: Path, original: str) -> bool:
    candidate = Path(original)
    if not candidate.is_absolute():
        candidate = workspace / candidate
    try:
        candidate.relative_to(workspace)
    except ValueError:
        return False
    current = workspace
    for part in candidate.relative_to(workspace).parts:
        current = current / part
        if current.is_symlink():
            return True
    return False
