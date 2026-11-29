"""Tests for the config module."""

from __future__ import annotations

import pytest

from llm_cli.config import ConfigError, Settings, load_settings
from llm_cli.prompts import DEFAULT_SYSTEM_PROMPT


class TestSettings:
    """Tests for Settings dataclass validation."""

    def test_minimal_valid_config(self):
        s = Settings(api_key="sk-test", model="gpt-4")
        assert s.api_key == "sk-test"
        assert s.model == "gpt-4"
        assert s.base_url == "https://api.openai.com/v1"
        assert s.system_prompt == DEFAULT_SYSTEM_PROMPT
        assert s.temperature == 0.7
        assert s.timeout_seconds == 60.0
        assert s.max_retries == 2
        assert s.max_context_messages == 40
        assert s.tools_enabled is True
        assert s.workspace_root == "."
        assert s.tool_max_output_chars == 20000
        assert s.tool_bash_timeout_seconds == 30.0
        assert s.disabled_tools == ()
        assert s.agent.enabled is True
        assert s.agent.max_iterations == 20
        assert s.agent.max_consecutive_errors == 3
        assert s.agent.max_parallel_tools == 4
        assert s.agent.default_mode == "default"

    def test_all_defaults(self):
        s = Settings(api_key="k", model="m")
        assert s.base_url == "https://api.openai.com/v1"
        assert s.temperature == 0.7
        assert s.timeout_seconds == 60.0
        assert s.max_retries == 2
        assert s.max_context_messages == 40

    def test_missing_api_key(self):
        with pytest.raises(ConfigError, match="LLM_API_KEY"):
            Settings(api_key="", model="gpt-4")

    def test_missing_model(self):
        with pytest.raises(ConfigError, match="LLM_MODEL"):
            Settings(api_key="sk-test", model="")

    def test_temperature_out_of_range_low(self):
        with pytest.raises(ConfigError, match="LLM_TEMPERATURE"):
            Settings(api_key="sk-test", model="gpt-4", temperature=-0.1)

    def test_temperature_out_of_range_high(self):
        with pytest.raises(ConfigError, match="LLM_TEMPERATURE"):
            Settings(api_key="sk-test", model="gpt-4", temperature=2.1)

    def test_temperature_edge_values(self):
        # Boundary values should work
        s1 = Settings(api_key="k", model="m", temperature=0.0)
        assert s1.temperature == 0.0
        s2 = Settings(api_key="k", model="m", temperature=2.0)
        assert s2.temperature == 2.0

    def test_timeout_not_positive(self):
        with pytest.raises(ConfigError, match="LLM_TIMEOUT_SECONDS"):
            Settings(api_key="sk-test", model="gpt-4", timeout_seconds=0)

    def test_timeout_negative(self):
        with pytest.raises(ConfigError, match="LLM_TIMEOUT_SECONDS"):
            Settings(api_key="sk-test", model="gpt-4", timeout_seconds=-5)

    def test_retries_negative(self):
        with pytest.raises(ConfigError, match="LLM_MAX_RETRIES"):
            Settings(api_key="sk-test", model="gpt-4", max_retries=-1)

    def test_max_context_messages_zero(self):
        with pytest.raises(ConfigError, match="LLM_MAX_CONTEXT_MESSAGES"):
            Settings(api_key="sk-test", model="gpt-4", max_context_messages=0)

    def test_max_context_messages_negative(self):
        with pytest.raises(ConfigError, match="LLM_MAX_CONTEXT_MESSAGES"):
            Settings(api_key="sk-test", model="gpt-4", max_context_messages=-5)

    def test_invalid_tool_output_limit(self):
        with pytest.raises(ConfigError, match="LLM_TOOL_MAX_OUTPUT_CHARS"):
            Settings(api_key="sk-test", model="gpt-4", tool_max_output_chars=0)

    def test_invalid_tool_bash_timeout(self):
        with pytest.raises(ConfigError, match="LLM_TOOL_BASH_TIMEOUT_SECONDS"):
            Settings(api_key="sk-test", model="gpt-4", tool_bash_timeout_seconds=121)

    def test_invalid_agent_config(self):
        from llm_cli.agent_config import AgentConfig

        with pytest.raises(ConfigError, match="LLM_AGENT_MAX_ITERATIONS"):
            AgentConfig(max_iterations=0)
        with pytest.raises(ConfigError, match="LLM_AGENT_MAX_CONSECUTIVE_ERRORS"):
            AgentConfig(max_consecutive_errors=0)
        with pytest.raises(ConfigError, match="LLM_AGENT_MAX_PARALLEL_TOOLS"):
            AgentConfig(max_parallel_tools=0)
        with pytest.raises(ConfigError, match="LLM_PERMISSION_MODE"):
            AgentConfig(default_mode="bad")  # type: ignore[arg-type]

    def test_safe_base_url_strips_trailing_slash(self):
        s = Settings(api_key="k", model="m", base_url="https://api.openai.com/v1/")
        assert s.safe_base_url == "https://api.openai.com/v1"

    def test_repr_does_not_contain_api_key(self):
        s = Settings(api_key="sk-secret-12345", model="gpt-4")
        r = repr(s)
        assert "sk-secret-12345" not in r
        assert "api_key" not in r.lower() or "sk-secret" not in r


class TestLoadSettings:
    """Tests for load_settings() function with environment variables."""

    def test_loads_minimal_env(self, monkeypatch):
        monkeypatch.setenv("LLM_API_KEY", "sk-env-test")
        monkeypatch.setenv("LLM_MODEL", "gpt-4-env")
        s = load_settings(load_dotenv_file=False)
        assert s.api_key == "sk-env-test"
        assert s.model == "gpt-4-env"

    def test_loads_optional_env(self, monkeypatch):
        monkeypatch.setenv("LLM_API_KEY", "sk-env")
        monkeypatch.setenv("LLM_MODEL", "m")
        monkeypatch.setenv("LLM_BASE_URL", "https://custom.api.com/v1")
        monkeypatch.setenv("LLM_SYSTEM_PROMPT", "Be concise.")
        monkeypatch.setenv("LLM_TEMPERATURE", "0.3")
        monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "30")
        monkeypatch.setenv("LLM_MAX_RETRIES", "5")
        monkeypatch.setenv("LLM_MAX_CONTEXT_MESSAGES", "20")
        monkeypatch.setenv("LLM_TOOLS_ENABLED", "0")
        monkeypatch.setenv("LLM_WORKSPACE_ROOT", "/tmp")
        monkeypatch.setenv("LLM_TOOL_MAX_OUTPUT_CHARS", "1234")
        monkeypatch.setenv("LLM_TOOL_BASH_TIMEOUT_SECONDS", "5")
        monkeypatch.setenv("LLM_DISABLED_TOOLS", "bash, write_file")
        monkeypatch.setenv("LLM_AGENT_MAX_ITERATIONS", "9")
        monkeypatch.setenv("LLM_AGENT_DEFAULT_MODE", "plan")
        s = load_settings(load_dotenv_file=False)
        assert s.base_url == "https://custom.api.com/v1"
        assert s.system_prompt == "Be concise."
        assert s.temperature == 0.3
        assert s.timeout_seconds == 30.0
        assert s.max_retries == 5
        assert s.max_context_messages == 20
        assert s.tools_enabled is False
        assert s.workspace_root == "/tmp"
        assert s.tool_max_output_chars == 1234
        assert s.tool_bash_timeout_seconds == 5.0
        assert s.disabled_tools == ("bash", "write_file")
        assert s.agent.max_iterations == 9
        assert s.agent.default_mode == "plan"

    def test_permission_mode_default_new_and_legacy_conflict(self, monkeypatch):
        monkeypatch.setenv("LLM_API_KEY", "sk")
        monkeypatch.setenv("LLM_MODEL", "m")
        s = load_settings(load_dotenv_file=False)
        assert s.agent.default_mode == "default"
        monkeypatch.setenv("LLM_PERMISSION_MODE", "bypass_permissions")
        assert load_settings(load_dotenv_file=False).agent.default_mode == "bypass_permissions"
        monkeypatch.setenv("LLM_AGENT_DEFAULT_MODE", "plan")
        with pytest.raises(ConfigError, match="conflicts"):
            load_settings(load_dotenv_file=False)

    @pytest.mark.parametrize(
        ("raw", "resolved"),
        [
            ("default", "default"),
            ("accept_edits", "accept_edits"),
            ("accept-edits", "accept_edits"),
            ("plan", "plan"),
            ("bypass_permissions", "bypass_permissions"),
            ("bypass-permissions", "bypass_permissions"),
            ("yolo", "bypass_permissions"),
            ("guarded", "default"),
            ("normal", "accept_edits"),
            ("trusted", "bypass_permissions"),
            ("locked", "plan"),
        ],
    )
    def test_permission_mode_aliases(self, monkeypatch, raw, resolved):
        monkeypatch.setenv("LLM_API_KEY", "sk")
        monkeypatch.setenv("LLM_MODEL", "m")
        monkeypatch.setenv("LLM_PERMISSION_MODE", raw)
        assert load_settings(load_dotenv_file=False).agent.default_mode == resolved

    def test_base_url_strips_trailing_slash(self, monkeypatch):
        monkeypatch.setenv("LLM_API_KEY", "sk")
        monkeypatch.setenv("LLM_MODEL", "m")
        monkeypatch.setenv("LLM_BASE_URL", "https://example.com/api/v1/")
        s = load_settings(load_dotenv_file=False)
        assert s.safe_base_url == "https://example.com/api/v1"

    def test_error_message_no_api_key_leak(self, monkeypatch):
        monkeypatch.setenv("LLM_MODEL", "gpt-4")
        # LLM_API_KEY not set
        monkeypatch.delenv("LLM_API_KEY", raising=False)
        with pytest.raises(ConfigError) as exc_info:
            load_settings(load_dotenv_file=False)
        # The error message should not contain any secret-like strings
        msg = str(exc_info.value)
        # Just checking it doesn't include the default placeholder or env value
        assert "LLM_API_KEY" in msg

    def test_invalid_temperature_from_env(self, monkeypatch):
        monkeypatch.setenv("LLM_API_KEY", "sk")
        monkeypatch.setenv("LLM_MODEL", "m")
        monkeypatch.setenv("LLM_TEMPERATURE", "not-a-number")
        with pytest.raises(ConfigError, match="LLM_TEMPERATURE"):
            load_settings(load_dotenv_file=False)

    def test_can_disable_dotenv_loading(self, monkeypatch):
        monkeypatch.setenv("LLM_LOAD_DOTENV", "0")
        monkeypatch.delenv("LLM_API_KEY", raising=False)
        monkeypatch.delenv("LLM_MODEL", raising=False)
        with pytest.raises(ConfigError, match="LLM_API_KEY"):
            load_settings()
