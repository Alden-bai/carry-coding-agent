"""Prompt cache policy."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PromptCachePolicy:
    """Cache-control switches for stable prompt channels."""

    system: bool = True
    tools: bool = True
    cache_type: str = "ephemeral"

    def block(self) -> dict[str, str]:
        return {"type": self.cache_type}
