"""Sensitive path detection and output redaction helpers."""

from __future__ import annotations

import re
import shlex
from pathlib import Path

from llm_cli.permissions.dangerous_commands import split_command_fragments, strip_safe_prefixes

SENSITIVE_BASH_READERS = {
    "cat",
    "head",
    "tail",
    "less",
    "more",
    "grep",
    "sed",
    "awk",
    "base64",
    "cp",
}

_SECRET_VALUE_RE = re.compile(
    r"(?i)\b("
    r"API_KEY|LLM_API_KEY|OPENAI_API_KEY|ANTHROPIC_API_KEY|"
    r"token|password|secret|private_key"
    r")\b\s*[:=]\s*([^\s\"']+)"
)
_AUTH_BEARER_RE = re.compile(r"(?i)\bAuthorization\s*:\s*Bearer\s+[A-Za-z0-9._~+/=-]+")
_PRIVATE_KEY_BLOCK_RE = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
    re.DOTALL,
)


def is_sensitive_path(path: str | Path) -> bool:
    """Return whether a path names a real credential-bearing file."""
    name = Path(path).name
    lowered = name.lower()
    if _is_allowed_env_template(lowered):
        return False
    if lowered == ".env" or lowered.startswith(".env."):
        return True
    if lowered in {
        "credentials.json",
        "service-account.json",
        ".netrc",
        ".pypirc",
        "id_rsa",
        "id_ed25519",
    }:
        return True
    return lowered.endswith((".key", ".pem"))


def sensitive_bash_access(command: str) -> str | None:
    """Detect obvious direct Bash access to sensitive files."""
    for fragment in split_command_fragments(command):
        stripped = strip_safe_prefixes(fragment)
        if _python_opens_sensitive_path(stripped):
            return stripped
        try:
            tokens = shlex.split(stripped, posix=True)
        except ValueError:
            tokens = stripped.split()
        if not tokens:
            continue
        executable = Path(tokens[0]).name
        if executable not in SENSITIVE_BASH_READERS:
            continue
        for token in tokens[1:]:
            if token.startswith("-"):
                continue
            if is_sensitive_path(token):
                return stripped
    return None


def redact_sensitive_text(value: object) -> object:
    """Recursively redact secret-like values before returning content to the model/UI."""
    if isinstance(value, str):
        return redact_sensitive_string(value)
    if isinstance(value, dict):
        redacted: dict[object, object] = {}
        for key, item in value.items():
            if _key_is_sensitive(str(key)):
                redacted[key] = "[REDACTED]"
            else:
                redacted[key] = redact_sensitive_text(item)
        return redacted
    if isinstance(value, list):
        return [redact_sensitive_text(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_sensitive_text(item) for item in value)
    return value


def redact_sensitive_string(text: str) -> str:
    redacted = _PRIVATE_KEY_BLOCK_RE.sub("[REDACTED]", text)
    redacted = _AUTH_BEARER_RE.sub("Authorization: Bearer [REDACTED]", redacted)
    redacted = _SECRET_VALUE_RE.sub(lambda match: f"{match.group(1)}=[REDACTED]", redacted)
    return redacted


def _is_allowed_env_template(lowered_name: str) -> bool:
    return lowered_name in {
        ".env.example",
        ".env.sample",
        ".env.template",
    } or lowered_name.startswith((".env.example.", ".env.sample.", ".env.template."))


def _python_opens_sensitive_path(fragment: str) -> bool:
    if not re.search(r"\bpython(?:\d+(?:\.\d+)?)?\b", fragment):
        return False
    return any(
        re.search(pattern, fragment)
        for pattern in (
            r"\bopen\(\s*['\"][^'\"]*\.env(?:\.[^'\"]*)?['\"]",
            r"\bPath\(\s*['\"][^'\"]*\.env(?:\.[^'\"]*)?['\"]\s*\)\.read_",
        )
    )


def _key_is_sensitive(key: str) -> bool:
    lowered = key.lower()
    return any(
        marker in lowered
        for marker in (
            "api_key",
            "authorization",
            "token",
            "password",
            "secret",
            "private_key",
            "credential",
        )
    )
