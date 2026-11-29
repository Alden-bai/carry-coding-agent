"""Run the fixed Lite A/B, resuming official results between pilot and full stages."""

import argparse
import asyncio
import csv
import fcntl
import filecmp
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from unittest.mock import patch

import yaml

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
DATA_HASH = "40d97b5c01aee436e4d1457cf8bebaa1f9fa1a417054d4397a0a13dd3dea806f"
FRAMEWORK = "e291570fe915b4efe4e35cb737faa0c1eef46b16"
ARMS = {"legacy40": 0, "summary32k": 32000}
METRICS = {"CSR": "IFCSR", "C-ISR": "IFISR", "BSR": "BSR", "FSR": "average", "F-ISR": "ISR"}


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


async def run_with_sandbox_limit(executor, limit, pilot_slots=None):
    from agent_probe.core.sandbox import Sandbox

    # AgentProbe schedules each task's constraint and browser judges independently.
    # Count whole sandbox lifetimes across inference, building and both judges.
    slots = asyncio.Semaphore(limit)
    run = Sandbox.run

    async def limited_run(sandbox):
        async with slots:
            return await run(sandbox)

    # The already-running pilot uses the upstream per-task judge limit of five.
    # Reserve its maximum remaining fan-out, returning slots as its checks finish.
    reserved = pilot_slots() if pilot_slots else 0
    if reserved >= limit:
        raise ValueError("concurrency must exceed the reserved pilot slots")
    for _ in range(reserved):
        await slots.acquire()

    async def release_pilot_slots():
        nonlocal reserved
        while reserved:
            await asyncio.sleep(5)
            still_needed = pilot_slots()
            while reserved > still_needed:
                slots.release()
                reserved -= 1

    with patch.object(Sandbox, "run", limited_run):
        watcher = asyncio.create_task(release_pilot_slots())
        try:
            await executor.run()
        finally:
            watcher.cancel()
            await asyncio.gather(watcher, return_exceptions=True)


def outstanding_pilot_slots(output, model, question):
    reserved = 0
    qid = str(question["task_id"])
    for arm in ARMS:
        base = output / "paired" / "mtacifbench" / arm / model
        if (base / "result" / f"{qid}.json").is_file():
            continue
        checked = len(list((base / "eval" / qid).glob("**/check_*/result.json")))
        reserved += min(5, max(1, len(question["function_checklist"]) - checked))
    return reserved


def inspect_results(output, questions, model):
    from benchmarks.mtacifbench.models import MTACIFBenchJudgement
    from benchmarks.mtacifbench.task import MTACIFBenchTask

    rows, judgments = [], {arm: [] for arm in ARMS}
    task = MTACIFBenchTask()
    for question in questions:
        qid = str(question["task_id"])
        round_ids = [r["round_id"] for r in question["rounds"]]
        row = {"task_id": qid}
        for arm in ARMS:
            base = output / "paired" / "mtacifbench" / arm / model
            path = base / "result" / f"{qid}.json"
            if not path.is_file():
                raise ValueError(f"missing {arm}/{qid}")
            record = json.loads(path.read_text())
            judge = record.get("judgement") or {}
            if record["inference"].get("error") or judge.get("error"):
                raise ValueError(f"invalid {arm}/{qid}: inspect {path}")
            item = MTACIFBenchJudgement.model_validate(judge)
            if (
                item.function_checklist_skipped
                or item.build_success is None
                or len(item.checks) != len(question["function_checklist"])
                or any(c.score is None or c.evaluation_error for c in item.checks)
                or [r.round_id for r in item.instruction_following_checks] != round_ids
            ):
                raise ValueError(f"incomplete scores for {arm}/{qid}: inspect {path}")
            infer = base / "infer" / qid
            activity = json.loads((infer / "compression.json").read_text())
            if len(activity) != len(round_ids):
                raise ValueError(f"missing turns in {arm}/{qid}")
            for r in round_ids:
                material = infer / "instruction_following" / f"round_{r}"
                if not json.loads((material / "context.json").read_text()):
                    raise ValueError(f"empty trace in {arm}/{qid}/{r}")
            judgments[arm].append(item)
            scores, _ = task.collect_metrics([item])
            row.update({f"{arm}_{k}": scores[v] for k, v in METRICS.items()})
            row[f"{arm}_first_trigger"] = next(
                (
                    r
                    for r, a in zip(round_ids, activity, strict=True)
                    if a["truncated"] or a["summaries"]
                ),
                None,
            )
            row[f"{arm}_summaries"] = activity[-1]["summaries"]
        rows.append(row)
    raw = {arm: task.collect_metrics(values)[0] for arm, values in judgments.items()}
    return rows, raw


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("agentprobe", "questions", "runtime", "sandbox-config", "output"):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument(
        "--no-cfs", action="store_true", help="omit unsupported CPU quota on rootless Docker"
    )
    p.add_argument("--stage", choices=["pilot", "remaining", "full"], required=True)
    p.add_argument(
        "--concurrency", type=int, default=32, help="full-stage sandbox limit (default 32)"
    )
    args = p.parse_args()
    if args.concurrency < 1:
        p.error("--concurrency must be positive")
    concurrency = 2 if args.stage == "pilot" else args.concurrency
    upstream, data, runtime, output = (
        x.resolve() for x in (args.agentprobe, args.questions, args.runtime, args.output)
    )
    server = tomllib.loads(args.sandbox_config.read_text())["server"]
    if hashlib.sha256(data.read_bytes()).hexdigest() != DATA_HASH:
        p.error("expected the pinned official Lite dataset")
    revision = subprocess.check_output(["git", "-C", upstream, "rev-parse", "HEAD"], text=True)
    if revision.strip() != FRAMEWORK:
        p.error("unexpected AgentProbe revision")
    sys.path[:0] = [str(upstream), str(PROJECT), str(HERE)]
    from agent_probe.config import EvalExperimentConfig, ModelConfig
    from agent_probe.core.factory import ExperimentFactory
    from dotenv import load_dotenv

    # Pinned upstream still reads this obsolete alias only for its Sonnet warning.
    if not hasattr(ModelConfig, "api_name"):
        ModelConfig.api_name = property(lambda self: self.model_name)
    if args.no_cfs:
        from agent_probe.core.sandbox import OpenSandbox

        original_create = OpenSandbox.create

        async def create_without_cfs(*args, resource, **kwargs):
            return await original_create(
                *args, resource={k: v for k, v in resource.items() if k != "cpu"}, **kwargs
            )

        OpenSandbox.create = staticmethod(create_without_cfs)
    load_dotenv(PROJECT / ".env")
    model = os.environ["LLM_MODEL"]
    if model != "mimo-v2.6-flash":
        p.error("both evaluation arms and judges require mimo-v2.6-flash")
    url = os.environ["LLM_BASE_URL"].rstrip("/")
    os.environ["MTAC_JUDGE_URL"] = url.removesuffix("/v1") + "/anthropic"
    os.environ["OFFLINE_PACKAGE_DIR"] = str(upstream / "data/offline_package")
    output.mkdir(parents=True, exist_ok=True)
    if args.stage != "pilot":
        # A full-stage resume can be queued before the remaining-only stage ends.
        # Serialize these two writers so a partially completed task is never reissued.
        batch_lock = (output / ".batch.lock").open("a")
        fcntl.flock(batch_lock, fcntl.LOCK_EX)
    runtime.mkdir(parents=True, exist_ok=True)
    for file in (PROJECT / "llm_cli").rglob("*.py"):
        dest = runtime / file.relative_to(PROJECT)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists() or not filecmp.cmp(file, dest, shallow=False):
            shutil.copyfile(file, dest)
    worker = runtime / "worker.py"
    if not worker.exists() or not filecmp.cmp(HERE / "worker.py", worker, shallow=False):
        shutil.copyfile(HERE / "worker.py", worker)
    questions = [json.loads(line) for line in data.read_text().splitlines()]
    chosen = {"pilot": questions[:1], "remaining": questions[1:], "full": questions}[args.stage]
    judge = yaml.safe_load(
        (upstream / "benchmarks/mtacifbench/data/judge_if_function.yaml").read_text()
    )
    for field in ["model", "function_model"]:
        judge[field].update(
            model_name=model, base_url="${MTAC_JUDGE_URL}", api_key="${LLM_API_KEY}"
        )
    judge["function_agent"]["mcp_host_path"] = str(upstream / "config/mcp/playwright.json")
    judge_path = output / "judge.yaml"
    judge_yaml = yaml.safe_dump(judge)
    if not judge_path.exists() or judge_path.read_text() != judge_yaml:
        judge_path.write_text(judge_yaml)
    sources = [*(PROJECT / "llm_cli").rglob("*.py"), *HERE.glob("*.py")]
    source_hash = hashlib.sha256()
    for file in sorted(sources):
        source_hash.update(str(file.relative_to(PROJECT)).encode())
        source_hash.update(file.read_bytes())
    manifest = {
        "project_sha256": source_hash.hexdigest(),
        "agentprobe_revision": FRAMEWORK,
        "lite_sha256": DATA_HASH,
        "model": model,
        "judge_model": model,
        "judge_protocol": "anthropic",
        "temperature": 0.7,
        "message_limit": 40,
        "thresholds": ARMS,
        "agent_iterations": 20,
        "docker_cpu_quota": not args.no_cfs,
        "task_ids": [q["task_id"] for q in questions],
        "model_base_url": url,
    }
    manifest_path = output / "manifest.json"
    if manifest_path.exists() and json.loads(manifest_path.read_text()) != manifest:
        p.error("run inputs changed; choose a fresh output directory")
    save(manifest_path, manifest)
    config = EvalExperimentConfig.model_validate(
        {
            "name": "paired",
            "output_dir": str(output),
            "concurrency": concurrency,
            "sandbox": {
                "host": f"127.0.0.1:{server['port']}",
                "api_key": server["api_key"],
                "use_server_proxy": True,
            },
            "models": {
                model: {
                    "base_url": url,
                    "model_name": model,
                    "api_key": os.environ["LLM_API_KEY"],
                    "timeout": 1800,
                }
            },
            "datasets": {
                "mtacifbench": {
                    "name": "mtacifbench",
                    "task_type": "benchmarks.mtacifbench.task.MTACIFBenchTask",
                    "data_dir": str(data.parent),
                    "judge_config_path": str(judge_path),
                    "options": {"include_ids": [str(q["task_id"]) for q in chosen]},
                }
            },
            "agents": {
                k: {
                    "type": "adapter.ProjectAgent",
                    "offline": True,
                    "offline_package_dir": str(runtime),
                    "params": {"threshold": v},
                }
                for k, v in ARMS.items()
            },
        }
    )
    os.chdir(upstream)
    executor = ExperimentFactory().create(config)
    if args.stage != "pilot":
        pilot_slots = None
        if args.stage == "remaining":

            def pilot_slots():
                return outstanding_pilot_slots(output, model, questions[0])

        save(
            output / f"{args.stage}-schedule.json",
            {
                "concurrency": concurrency,
                "shared_sandbox_limit": concurrency,
                "initial_pilot_reservation": pilot_slots() if pilot_slots else 0,
                "task_ids": [q["task_id"] for q in chosen],
            },
        )
        asyncio.run(run_with_sandbox_limit(executor, concurrency, pilot_slots))
    else:
        asyncio.run(executor.run())
    rows, raw = inspect_results(output, chosen, model)
    with (output / f"{args.stage}-tasks.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    scores = {}
    for label, key in METRICS.items():
        a, b = raw["legacy40"][key], raw["summary32k"][key]
        scores[label] = {"old_percent": a, "new_percent": b, "delta_pp": b - a}
    save(
        output / f"{args.stage}-scores.json",
        {
            "pairs": len(rows),
            "scores": scores,
            "raw_official_metrics": raw,
            "triggered_tasks": {
                arm: sum(row[f"{arm}_first_trigger"] is not None for row in rows) for arm in ARMS
            },
        },
    )
    print(scores)


if __name__ == "__main__":
    main()
