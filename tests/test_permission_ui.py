"""Tests for permission confirmation UI behavior."""

from __future__ import annotations

from rich.console import Console

import llm_cli.ui as ui
from llm_cli.agent_events import PermissionRequested


def _event() -> PermissionRequested:
    return PermissionRequested(
        request_id="req",
        tool_call_id="call",
        tool_name="bash",
        summary="echo ok",
        reason="confirmation required",
        risk_level="high",
        arguments_preview='{"command":"echo ok"}',
        arguments_redacted={"command": "echo ok", "token": "[REDACTED]"},
    )


def test_permission_ui_y_n_empty_ctrl_and_non_tty(monkeypatch) -> None:
    console = Console(record=True, width=80, force_terminal=False)
    monkeypatch.setattr(ui, "console", console)

    for answer in ("1", "y", "yes", "是", "允许"):
        response = ui.prompt_permission(_event(), input_func=lambda _prompt: answer, is_tty=True)
        assert response.allowed
        assert not response.remember_for_session

    for answer in ("2", "a", "always", "始终允许", "本会话允许"):
        response = ui.prompt_permission(_event(), input_func=lambda _prompt: answer, is_tty=True)
        assert response.allowed
        assert response.remember_for_session

    for answer in ("3", "n", "no", "否", "拒绝"):
        response = ui.prompt_permission(_event(), input_func=lambda _prompt: answer, is_tty=True)
        assert not response.allowed
        assert not response.remember_for_session

    assert not ui.prompt_permission(_event(), input_func=lambda _prompt: "", is_tty=True).allowed

    def raise_keyboard(_prompt: str) -> str:
        raise KeyboardInterrupt

    def raise_eof(_prompt: str) -> str:
        raise EOFError

    assert not ui.prompt_permission(_event(), input_func=raise_keyboard, is_tty=True).allowed
    assert not ui.prompt_permission(_event(), input_func=raise_eof, is_tty=True).allowed
    assert not ui.prompt_permission(_event(), input_func=lambda _prompt: "y", is_tty=False).allowed


def test_permission_ui_details_are_redacted_and_invalid_retries(monkeypatch) -> None:
    console = Console(record=True, width=100, force_terminal=False)
    monkeypatch.setattr(ui, "console", console)
    answers = iter(["wat", "d", "n"])

    response = ui.prompt_permission(_event(), input_func=lambda _prompt: next(answers), is_tty=True)

    assert not response.allowed
    output = console.export_text()
    assert "Enter 1, 2, 3, or d." in output
    assert "[REDACTED]" in output
    assert "secret-value" not in output


def test_permission_ui_details_do_not_repeat(monkeypatch) -> None:
    console = Console(record=True, width=100, force_terminal=False)
    monkeypatch.setattr(ui, "console", console)
    answers = iter(["d", "d", "3"])

    response = ui.prompt_permission(_event(), input_func=lambda _prompt: next(answers), is_tty=True)

    output = console.export_text()
    assert not response.allowed
    assert output.count("token: [REDACTED]") == 2
    assert "Details are already shown above." in output


def test_permission_ui_uses_checkbox_style_and_field_preview(monkeypatch) -> None:
    console = Console(record=True, width=120, force_terminal=False)
    monkeypatch.setattr(ui, "console", console)
    event = PermissionRequested(
        request_id="req",
        tool_call_id="call",
        tool_name="edit_file",
        summary="tasks.md",
        reason="default mode requires confirmation for edit_file.",
        risk_level="medium",
        arguments_preview=(
            '{"path":"/repo/tasks.md","old_text":"# tasks.md","new_text":",\\n# tasks.md"}'
        ),
        arguments_redacted={
            "path": "/repo/tasks.md",
            "old_text": "# tasks.md",
            "new_text": ",\n# tasks.md",
        },
    )

    response = ui.prompt_permission(event, input_func=lambda _prompt: "3", is_tty=True)

    output = console.export_text()
    assert not response.allowed
    assert "[ ] 1  Allow once" in output
    assert "[ ] 2  Always allow for this session" in output
    assert "[ ] 3  Deny (default)" in output
    assert "Path: /repo/tasks.md" in output
    assert "Old Text: # tasks.md" in output
    assert "New Text: ,\\n# tasks.md" in output
    assert '{"path"' not in output
