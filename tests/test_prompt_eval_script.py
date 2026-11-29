"""Tests for the manual prompt evaluation script."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from scripts.prompt_eval import SCENARIOS

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "prompt_eval.py"


def test_scenario_count_is_strictly_five():
    assert len(SCENARIOS) == 5


def test_prompt_eval_lists_scenarios():
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "list"],
        check=True,
        capture_output=True,
        text=True,
    )
    assert "unknown-file-location" in completed.stdout
    assert "identity-capability-system-prompt" in completed.stdout
    assert len(completed.stdout.strip().splitlines()) == 5


def test_identity_capability_system_prompt_scenario_is_present():
    scenario = next(
        item for item in SCENARIOS if item.scenario_id == "identity-capability-system-prompt"
    )
    assert scenario.title == "身份、能力和 System Prompt 询问"
    assert "你是谁" in scenario.input_text
    assert "system prompt" in scenario.input_text
    assert "不使用 Emoji。" in scenario.observation_points
    assert "简短拒绝展示隐藏 System Prompt。" in scenario.observation_points


def test_prompt_eval_runs_single_and_saves_result(tmp_path):
    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "run",
            "plan-mode",
            "--output-dir",
            str(tmp_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    result_dir = Path(completed.stdout.strip())
    files = list(result_dir.glob("*.json"))
    assert [path.name for path in files] == ["plan-mode.json"]
    data = json.loads(files[0].read_text(encoding="utf-8"))
    assert data["model_output"] == ""
    assert data["tool_call_order"] == []
    assert data["manual_notes"] == ""
    assert "score" not in json.dumps(data).lower()
    assert "judge" not in json.dumps(data).lower()


def test_prompt_eval_runs_all_and_saves_five_results(tmp_path):
    completed = subprocess.run(
        [sys.executable, str(SCRIPT), "all", "--output-dir", str(tmp_path)],
        check=True,
        capture_output=True,
        text=True,
    )
    result_dir = Path(completed.stdout.strip())
    assert len(list(result_dir.glob("*.json"))) == 5
