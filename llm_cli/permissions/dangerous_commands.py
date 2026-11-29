"""Hard-block detection for clearly dangerous shell commands."""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass

from llm_cli.permissions.models import DangerousCommandMatch


@dataclass(frozen=True, slots=True)
class DangerousCommandPattern:
    pattern_id: str
    reason_code: str
    description: str
    regex: re.Pattern[str]


_SEP_RE = re.compile(r"\s*(?:&&|\|\||[;|]|\n+)\s*")
_SPACE_RE = re.compile(r"[ \t\r\f\v]+")
_PREFIX_RE = re.compile(
    r"^(?:(?:sudo|command|builtin|env)(?:\s+(?:-[A-Za-z0-9_=:-]+|[A-Za-z_]\w*=\S+))*\s+)+",
    re.IGNORECASE,
)
_RM_FLAGS_RE = re.compile(r"^rm\s+(?P<flags>(?:-\S+\s+)*)?(?P<targets>.+)$", re.IGNORECASE)
_SYSTEM_TARGET_RE = re.compile(
    r"^(?:/|/\*|/(?:etc|usr|var|bin|sbin|lib|lib64|boot|dev|proc|sys|root|home)(?:/.*)?|\$HOME|~)$",
    re.IGNORECASE,
)
_REMOTE_EXEC_RE = re.compile(
    r"\b(?:curl|wget)\b[^\n;|&]*(?:https?://|www\.)[^\n;|&]*\|\s*"
    r"(?:sudo\s+)?(?:sh|bash|python|python3|perl)\b",
    re.IGNORECASE,
)
_SHELL_C_RE = re.compile(r"^(?:bash|sh|zsh|dash)\s+-c\s+(.+)$", re.IGNORECASE)
_UNCERTAIN_RM_TARGET_RE = re.compile(r"(?:^~?$|^\$|^\$\{|[`]|\$\(|[*?[])")
_BROAD_RM_TARGETS = {
    ".",
    "./",
    "..",
    "../",
    "*",
    "./*",
    ".*",
    "../*",
}


class DangerousCommandDetector:
    """Detect irreversible system-level commands without executing shell expansion."""

    patterns: tuple[DangerousCommandPattern, ...] = (
        DangerousCommandPattern(
            "mkfs",
            "dangerous_command_blocked",
            "Filesystem formatting commands are blocked.",
            re.compile(r"^(?:mkfs(?:\.\w+)?|mke2fs)\b", re.IGNORECASE),
        ),
        DangerousCommandPattern(
            "block_device_write",
            "dangerous_command_blocked",
            "Direct writes to block devices are blocked.",
            re.compile(
                r"(?:>\s*/dev/(?:sd[a-z]\d*|vd[a-z]\d*|xvd[a-z]\d*|nvme\d+n\d+p?\d*|disk\d+)\b"
                r"|\bof=/dev/(?:sd[a-z]\d*|vd[a-z]\d*|xvd[a-z]\d*|nvme\d+n\d+p?\d*|disk\d+)\b)",
                re.IGNORECASE,
            ),
        ),
        DangerousCommandPattern(
            "disk_overwrite",
            "dangerous_command_blocked",
            "Disk overwrite or wipe commands are blocked.",
            re.compile(
                r"^(?:(?:dd)\b.*\b(?:if=/dev/(?:zero|urandom|random)|of=/dev/)|"
                r"(?:shred|wipefs|blkdiscard)\b.*\s/dev/)",
                re.IGNORECASE,
            ),
        ),
        DangerousCommandPattern(
            "power_control",
            "dangerous_command_blocked",
            "Shutdown and reboot commands are blocked.",
            re.compile(r"^(?:shutdown|reboot|halt|poweroff)\b", re.IGNORECASE),
        ),
        DangerousCommandPattern(
            "fork_bomb",
            "dangerous_command_blocked",
            "Fork bombs are blocked.",
            re.compile(r":\s*\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;?\s*:", re.IGNORECASE),
        ),
        DangerousCommandPattern(
            "destructive_permissions",
            "dangerous_command_blocked",
            "Recursive destructive permission changes on system paths are blocked.",
            re.compile(
                r"^(?:chmod|chown|chgrp)\b.*\s-(?:\S*[R]\S*)\s+.*\s/(?:etc|usr|var|bin|sbin|lib|boot|dev|proc|sys)\b",
                re.IGNORECASE,
            ),
        ),
    )

    def detect(self, command: str) -> DangerousCommandMatch | None:
        normalized = normalize_command(command)
        if not normalized:
            return None
        remote_exec = _REMOTE_EXEC_RE.search(normalized)
        if remote_exec is not None:
            return DangerousCommandMatch(
                pattern_id="remote_script_execution",
                reason_code="dangerous_command_blocked",
                description="Downloading a remote script and executing it immediately is blocked.",
                command_fragment=remote_exec.group(0),
            )
        fork_match = self.patterns[4].regex.search(normalized)
        if fork_match is not None:
            pattern = self.patterns[4]
            return DangerousCommandMatch(
                pattern_id=pattern.pattern_id,
                reason_code=pattern.reason_code,
                description=pattern.description,
                command_fragment=fork_match.group(0),
            )
        for fragment in split_command_fragments(normalized):
            stripped = strip_safe_prefixes(fragment)
            shell_c_match = _detect_shell_c(stripped)
            if shell_c_match is not None:
                return shell_c_match
            rm_match = _detect_recursive_force_rm(stripped)
            if rm_match is not None:
                return rm_match
            for pattern in self.patterns:
                match = pattern.regex.search(stripped)
                if match is None:
                    continue
                return DangerousCommandMatch(
                    pattern_id=pattern.pattern_id,
                    reason_code=pattern.reason_code,
                    description=pattern.description,
                    command_fragment=match.group(0),
                )
        return None


def normalize_command(command: str) -> str:
    """Normalize whitespace without applying shell expansion."""
    return _SPACE_RE.sub(" ", command.strip())


def split_command_fragments(command: str) -> tuple[str, ...]:
    return tuple(fragment.strip() for fragment in _SEP_RE.split(command) if fragment.strip())


def strip_safe_prefixes(fragment: str) -> str:
    previous = ""
    current = fragment.strip()
    while current != previous:
        previous = current
        current = _PREFIX_RE.sub("", current).strip()
    return current


def _detect_recursive_force_rm(fragment: str) -> DangerousCommandMatch | None:
    try:
        tokens = shlex.split(fragment, posix=True)
    except ValueError:
        tokens = fragment.split()
    if not tokens or _path_like_name(tokens[0]) != "rm":
        return None
    flags: list[str] = []
    targets: list[str] = []
    parsing_flags = True
    for token in tokens[1:]:
        if parsing_flags and token == "--":
            parsing_flags = False
            continue
        if parsing_flags and token.startswith("-"):
            flags.append(token)
            continue
        parsing_flags = False
        targets.append(token)
    if not _has_recursive_force_flags(flags):
        return None
    flags_text = " ".join(flags)
    if not targets:
        return DangerousCommandMatch(
            pattern_id="recursive_force_rm_no_target",
            reason_code="dangerous_command_blocked",
            description="Recursive forced deletion without a clear target is blocked.",
            command_fragment=f"rm {flags_text}".strip(),
        )
    for target in targets:
        normalized_target = target.rstrip("/") if target not in {"/", "./", "../"} else target
        if (
            _SYSTEM_TARGET_RE.match(target)
            or target in _BROAD_RM_TARGETS
            or normalized_target in _BROAD_RM_TARGETS
            or _UNCERTAIN_RM_TARGET_RE.search(target)
        ):
            return DangerousCommandMatch(
                pattern_id="recursive_force_rm_unsafe_target",
                reason_code="dangerous_command_blocked",
                description="Recursive forced deletion of an unsafe or unclear target is blocked.",
                command_fragment=f"rm {flags_text} {target}".strip(),
            )
    return None


def _has_recursive_force_flags(flags: list[str]) -> bool:
    recursive = False
    force = False
    for flag in flags:
        lowered = flag.lower()
        if lowered in {"--recursive", "--dir"}:
            recursive = True
        if lowered == "--force":
            force = True
        if lowered.startswith("-") and not lowered.startswith("--"):
            letters = lowered.lstrip("-")
            recursive = recursive or "r" in letters
            force = force or "f" in letters
    return recursive and force


def _detect_shell_c(fragment: str) -> DangerousCommandMatch | None:
    try:
        tokens = shlex.split(fragment, posix=True)
    except ValueError:
        tokens = ()
    if (
        len(tokens) >= 3
        and _path_like_name(tokens[0]) in {"bash", "sh", "zsh", "dash"}
        and tokens[1] == "-c"
    ):
        return DangerousCommandDetector().detect(tokens[2])
    match = _SHELL_C_RE.match(fragment)
    if match is None:
        return None
    return DangerousCommandDetector().detect(match.group(1).strip("'\""))


def _path_like_name(value: str) -> str:
    return value.rsplit("/", 1)[-1].lower()
