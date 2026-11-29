"""Transient system-reminder messages."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

ReminderScope = Literal["conversation", "turn"]


@dataclass(frozen=True, slots=True)
class SystemReminder:
    name: str
    content: str
    scope: ReminderScope
    priority: int = 100

    def render(self) -> str:
        return f"<system-reminder>\n{self.content.strip()}\n</system-reminder>"

    def to_message(self) -> dict[str, str]:
        return {"role": "user", "content": self.render()}


def render_reminder_messages(
    reminders: Sequence[SystemReminder],
    *,
    scope: ReminderScope,
) -> list[dict[str, str]]:
    indexed = [
        (index, reminder)
        for index, reminder in enumerate(reminders)
        if reminder.scope == scope and reminder.content.strip()
    ]
    indexed.sort(key=lambda item: (item[1].priority, item[0]))
    return [reminder.to_message() for _index, reminder in indexed]


def should_inject_full_plan_reminder(iteration: int) -> bool:
    """Return True for the 1-based Plan Mode reminder schedule."""
    return iteration == 1 or (iteration > 0 and iteration % 5 == 0)


PLAN_MODE_REMINDER = """当前处于只读规划模式。
- 如需使用工具，只允许使用 read_file、glob 和 grep。
- 不要修改文件。
- 不要执行 Bash。
- 执行层会拒绝写入、编辑和 Bash 工具调用；不要尝试绕过。
- 输出分步骤计划。
- 标明涉及的文件。
- 标明风险。
- 标明测试或验证方式。
- 不要声称代码已经被修改或执行。"""


def build_plan_mode_reminders(iteration: int, *, mode: str) -> tuple[SystemReminder, ...]:
    if mode != "plan" or not should_inject_full_plan_reminder(iteration):
        return ()
    return (
        SystemReminder(
            name="plan_mode",
            content=PLAN_MODE_REMINDER,
            scope="turn",
            priority=10,
        ),
    )
