"""AgentProbe adapter. Each instance lives for one paired arm's task."""

import json
import shlex
from pathlib import Path

from agent_probe.core.agent import BaseAgent
from agent_probe.core.sandbox import ExecResult


class ProjectAgent(BaseAgent):
    project_instruction_filenames = ("AGENTS.md",)

    async def install(self, sb):
        self.state = None
        self.trace = []
        self.rounds = []
        self.runtime = self.agent_config.offline_mount_path
        return await sb.exec_cmd(f"{self.runtime}/python/bin/python3 --version")

    async def run_prompt(self, sb, prompt):
        request = {
            "prompt": prompt,
            "state": self.state,
            "model": self.model_config.model_name,
            "base_url": self.model_config.base_url,
            "api_key": self.model_config.api_key,
            "threshold": self.agent_config.params["threshold"],
        }
        # The worker consumes and unlinks the input before invoking any project tools.
        request_file = f"/tmp/mtac-{sb.session_id}.input"
        result_file = f"/tmp/mtac-{sb.session_id}.output"
        await sb.write_file(request_file, json.dumps(request, ensure_ascii=False))
        result = await sb.exec_cmd(
            f"cd {shlex.quote(sb.spec.workspace)} && "
            f"PYTHONPATH={self.runtime}:{self.runtime}/vendor "
            f"{self.runtime}/python/bin/python3 {self.runtime}/worker.py {request_file} {result_file}",
            timeout_sec=self.model_config.timeout,
        )
        if result.exit_code:
            return result
        payload = json.loads(await sb.read_file(result_file))
        await sb.exec_cmd(f"rm -f -- {result_file}")
        self.state = payload["state"]
        self.trace.extend(payload["trace"])
        self.rounds.append(
            {
                "truncated": self.state["truncated"],
                "summaries": self.state["summaries"],
                "stop": payload["stop"],
            }
        )
        return ExecResult(stdout=payload["final"], stderr="", exit_code=0)

    async def collect_traces(self, sb, output_dir: Path):
        traces = output_dir / "traces"
        traces.mkdir(parents=True, exist_ok=True)
        (traces / f"{sb.session_id}.jsonl").write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in self.trace)
        )
        (output_dir / "compression.json").write_text(json.dumps(self.rounds, indent=2))
