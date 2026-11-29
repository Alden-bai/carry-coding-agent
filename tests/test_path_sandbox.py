"""Tests for workspace path sandbox behavior."""

from __future__ import annotations

import os
from pathlib import Path, PureWindowsPath

import pytest

from llm_cli.permissions.path_sandbox import InvalidPathError, PathSandbox, PathSandboxError


def test_path_sandbox_allows_relative_absolute_and_targets(tmp_path: Path) -> None:
    (tmp_path / "dir").mkdir()
    (tmp_path / "dir" / "a.txt").write_text("ok", encoding="utf-8")
    sandbox = PathSandbox(tmp_path)

    existing = sandbox.resolve_existing("dir/a.txt")
    assert existing.path == (tmp_path / "dir" / "a.txt").resolve()
    assert existing.relative_path == "dir/a.txt"
    absolute = sandbox.resolve_existing(tmp_path / "dir" / "a.txt")
    assert absolute.relative_path == "dir/a.txt"
    target = sandbox.resolve_target("new/nested/file.txt")
    assert target.relative_path == "new/nested/file.txt"


def test_path_sandbox_rejects_escape_empty_nul_and_prefix(tmp_path: Path) -> None:
    outside = tmp_path.parent / f"{tmp_path.name}-backup"
    outside.mkdir()
    (outside / "x.txt").write_text("bad", encoding="utf-8")
    sandbox = PathSandbox(tmp_path)

    with pytest.raises(PathSandboxError):
        sandbox.resolve_existing("../x.txt")
    with pytest.raises(PathSandboxError):
        sandbox.resolve_existing(outside / "x.txt")
    with pytest.raises(InvalidPathError):
        sandbox.resolve_existing("")
    with pytest.raises(InvalidPathError):
        sandbox.resolve_existing("bad\x00path")


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="symlink not available")
def test_path_sandbox_blocks_symlink_escape_for_existing_and_target(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside-sandbox.txt"
    outside.write_text("bad", encoding="utf-8")
    link = tmp_path / "link"
    link.symlink_to(outside)
    outside_dir = tmp_path.parent / "outside-dir"
    outside_dir.mkdir(exist_ok=True)
    dir_link = tmp_path / "dir_link"
    dir_link.symlink_to(outside_dir, target_is_directory=True)
    sandbox = PathSandbox(tmp_path)

    with pytest.raises(PathSandboxError):
        sandbox.resolve_existing("link")
    with pytest.raises(PathSandboxError):
        sandbox.resolve_target("dir_link/new.txt")


def test_windows_path_string_does_not_escape_on_posix(tmp_path: Path) -> None:
    sandbox = PathSandbox(tmp_path)
    target = sandbox.resolve_target(str(PureWindowsPath("nested") / "file.txt"))
    assert "nested" in target.relative_path
