"""System Prompt assembly."""

from __future__ import annotations

from collections.abc import Sequence

from llm_cli.prompt.sections import Section, default_sections

SECTION_SEPARATOR = "\n\n---\n\n"


class SystemPromptAssembler:
    """Assemble cache-stable System Prompt text from static sections."""

    def __init__(self, sections: Sequence[Section] | None = None) -> None:
        self._sections = tuple(default_sections() if sections is None else sections)

    def assemble(self) -> str:
        rendered: list[str] = []
        ordered = sorted(enumerate(self._sections), key=lambda item: (item[1].priority, item[0]))
        for _index, section in ordered:
            content = section.content.strip()
            if not section.enabled or not content:
                continue
            rendered.append(f"## {section.name}\n\n{content}")
        return SECTION_SEPARATOR.join(rendered)
