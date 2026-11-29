"""Default stable System Prompt text."""

from llm_cli.prompt.assembler import SystemPromptAssembler

DEFAULT_SYSTEM_PROMPT = SystemPromptAssembler().assemble()
