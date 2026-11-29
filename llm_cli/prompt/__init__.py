"""Prompt assembly primitives for stable system, message, and tools channels."""

from llm_cli.prompt.assembler import SystemPromptAssembler
from llm_cli.prompt.cache import PromptCachePolicy
from llm_cli.prompt.environment import EnvironmentContext, build_environment_context
from llm_cli.prompt.payload import assemble_api_payload
from llm_cli.prompt.reminders import (
    SystemReminder,
    build_plan_mode_reminders,
    should_inject_full_plan_reminder,
)
from llm_cli.prompt.sections import (
    BehaviorSection,
    CodeQualitySection,
    IdentitySection,
    OutputStyleSection,
    Section,
    SectionPriority,
    SecuritySection,
    TaskPatternSection,
    ToolUsageSection,
    default_sections,
)

__all__ = [
    "BehaviorSection",
    "CodeQualitySection",
    "EnvironmentContext",
    "IdentitySection",
    "OutputStyleSection",
    "PromptCachePolicy",
    "Section",
    "SectionPriority",
    "SecuritySection",
    "SystemPromptAssembler",
    "SystemReminder",
    "TaskPatternSection",
    "ToolUsageSection",
    "assemble_api_payload",
    "build_environment_context",
    "build_plan_mode_reminders",
    "default_sections",
    "should_inject_full_plan_reminder",
]
