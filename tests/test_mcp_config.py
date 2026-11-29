"""Tests for MCP configuration parsing and loading."""

from __future__ import annotations

from pathlib import Path

import pytest

from llm_cli.mcp.config import MCPServerConfig, expand_mapping, parse_server_config
from llm_cli.mcp.config_loader import load_mcp_server_configs
from llm_cli.mcp.errors import MCPConfigError


def test_server_config_validates_and_redacts_secret_repr() -> None:
    config = parse_server_config(
        {
            "name": "remote",
            "transport": "streamable_http",
            "url": "https://example.test/mcp",
            "headers": {"Authorization": "Bearer ${TOKEN}"},
        },
        source="test",
        environ={"TOKEN": "placeholder"},
    )

    assert config.headers["Authorization"] == "Bearer placeholder"
    assert "placeholder" not in repr(config)
    assert "[REDACTED]" in repr(config)


@pytest.mark.parametrize(
    "raw",
    [
        {"name": "", "transport": "stdio", "command": "python"},
        {"name": "x", "transport": "unknown", "command": "python"},
        {"name": "x", "transport": "stdio"},
        {"name": "x", "transport": "streamable_http", "url": "file:///tmp/x"},
        {"name": "x", "transport": "stdio", "command": "python", "url": "https://x"},
        {"name": "x", "transport": "stdio", "command": "python", "args": "bad"},
        {"name": "x", "transport": "stdio", "command": "python", "extra": True},
    ],
)
def test_server_config_rejects_invalid_fields(raw: dict[str, object]) -> None:
    with pytest.raises(MCPConfigError):
        parse_server_config(raw, source="test", environ={})


def test_expand_mapping_reports_missing_var_without_value() -> None:
    with pytest.raises(MCPConfigError) as exc_info:
        expand_mapping({"PRIVATE_TOKEN": "${PRIVATE_TOKEN}"}, {}, context="x")
    assert "PRIVATE_TOKEN" in str(exc_info.value)


def test_disabled_server_does_not_require_missing_env() -> None:
    config = parse_server_config(
        {
            "name": "remote",
            "transport": "streamable_http",
            "url": "https://example.test/mcp",
            "enabled": False,
            "headers": {"Authorization": "Bearer ${REMOTE_MCP_TOKEN}"},
        },
        source="test",
        environ={},
    )
    assert config.enabled is False


def test_three_layer_yaml_merges_by_server_name(tmp_path: Path) -> None:
    user = tmp_path / "user.yaml"
    project = tmp_path / "project.yaml"
    local = tmp_path / "local.yaml"
    user.write_text(
        """
mcp_servers:
  - name: context7
    transport: stdio
    command: python
    args: ["-m", "fake"]
    request_timeout_seconds: 30
  - name: disabled
    transport: stdio
    command: python
""",
        encoding="utf-8",
    )
    project.write_text(
        """
mcp_servers:
  - name: context7
    request_timeout_seconds: 5
  - name: remote
    transport: streamable_http
    url: https://example.test/mcp
""",
        encoding="utf-8",
    )
    local.write_text(
        """
mcp_servers:
  - name: disabled
    enabled: false
""",
        encoding="utf-8",
    )

    configs = load_mcp_server_configs(tmp_path, paths=(user, project, local), environ={})

    by_name = {config.name: config for config in configs}
    assert by_name["context7"].request_timeout_seconds == 5
    assert by_name["remote"].transport == "streamable_http"
    assert by_name["disabled"].enabled is False


def test_duplicate_server_name_in_same_file_errors(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(
        """
mcp_servers:
  - name: dup
    transport: stdio
    command: python
  - name: dup
    transport: stdio
    command: python
""",
        encoding="utf-8",
    )
    missing = tmp_path / "missing.yaml"
    with pytest.raises(MCPConfigError):
        load_mcp_server_configs(tmp_path, paths=(path, missing, missing), environ={})


def test_config_dataclass_repr_redacts_env() -> None:
    config = MCPServerConfig(
        name="private",
        transport="stdio",
        command="python",
        env={"PRIVATE_TOKEN": "placeholder"},
    )
    assert "placeholder" not in repr(config)
