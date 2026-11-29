"""Shared utility functions for tools."""

from __future__ import annotations

from dataclasses import dataclass

TRUNCATION_NOTICE = "\n\n[truncated: output exceeded {limit} characters]"


@dataclass(frozen=True, slots=True)
class TruncatedText:
    text: str
    truncated: bool
    original_length: int


def truncate_text(text: str, max_chars: int) -> TruncatedText:
    """Limit text to max_chars and append a short readable notice."""
    if max_chars < 1:
        max_chars = 1
    original_length = len(text)
    if original_length <= max_chars:
        return TruncatedText(text=text, truncated=False, original_length=original_length)
    notice = TRUNCATION_NOTICE.format(limit=max_chars)
    keep = max(0, max_chars - len(notice))
    return TruncatedText(
        text=text[:keep] + notice,
        truncated=True,
        original_length=original_length,
    )


def is_probably_binary(data: bytes) -> bool:
    """Detect binary content with a conservative null-byte check."""
    return b"\x00" in data
