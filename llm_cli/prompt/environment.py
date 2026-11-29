"""Environment context rendering for transient user messages."""

from __future__ import annotations

import os
import platform
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class EnvironmentContext:
    cwd: str
    platform: str
    shell: str | None = None

    def render(self) -> str:
        lines = ["<environment>", f"cwd: {self.cwd}", f"platform: {self.platform}"]
        if self.shell:
            lines.append(f"shell: {self.shell}")
        lines.append("</environment>")
        return "\n".join(lines)

    def to_message(self) -> dict[str, str]:
        return {"role": "user", "content": self.render()}


def build_environment_context(workspace_root: str | Path | None = None) -> EnvironmentContext:
    cwd = Path(workspace_root or os.getcwd()).expanduser().resolve()
    shell = Path(os.environ.get("SHELL", "")).name or None
    return EnvironmentContext(
        cwd=str(cwd),
        platform=platform.system().lower(),
        shell=shell,
    )
