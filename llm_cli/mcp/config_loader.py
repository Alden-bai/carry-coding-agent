"""Three-layer MCP YAML configuration loader."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml

from llm_cli.mcp.config import MCPServerConfig, parse_server_config
from llm_cli.mcp.errors import MCPConfigError


def default_mcp_config_paths(workspace_root: str | Path) -> tuple[Path, Path, Path]:
    workspace = Path(workspace_root).expanduser().resolve()
    return (
        Path("~/.config/llm-cli/config.yaml").expanduser(),
        workspace / ".mewcode" / "config.yaml",
        workspace / ".mewcode" / "config.local.yaml",
    )


def load_mcp_server_configs(
    workspace_root: str | Path,
    *,
    environ: Mapping[str, str] | None = None,
    paths: tuple[Path, Path, Path] | None = None,
) -> list[MCPServerConfig]:
    """Load user, project and local MCP configs, merging servers by name."""
    config_paths = paths or default_mcp_config_paths(workspace_root)
    merged: dict[str, dict[str, Any]] = {}
    sources: dict[str, str] = {}
    for path in config_paths:
        data = _load_yaml(path)
        if data is None:
            continue
        servers = data.get("mcp_servers", [])
        if servers is None:
            servers = []
        if not isinstance(servers, list):
            raise MCPConfigError(f"{path}: mcp_servers must be a list")
        seen: set[str] = set()
        for index, item in enumerate(servers):
            if not isinstance(item, dict):
                raise MCPConfigError(f"{path}: mcp_servers[{index}] must be an object")
            name = item.get("name")
            if not isinstance(name, str):
                raise MCPConfigError(f"{path}: mcp_servers[{index}] requires name")
            if name in seen:
                raise MCPConfigError(f"{path}: duplicate MCP server name {name}")
            seen.add(name)
            merged[name] = {**merged.get(name, {}), **item}
            sources[name] = str(path)
    return [
        parse_server_config(raw, source=sources[name], environ=environ)
        for name, raw in merged.items()
    ]


def _load_yaml(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise MCPConfigError(f"{path}: invalid YAML: {exc.__class__.__name__}") from exc
    if loaded is None:
        return {}
    if not isinstance(loaded, dict):
        raise MCPConfigError(f"{path}: config must be a mapping")
    return loaded
