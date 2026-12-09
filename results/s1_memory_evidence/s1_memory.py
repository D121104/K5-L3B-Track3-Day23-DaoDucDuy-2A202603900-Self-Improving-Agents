"""S1-only drift runner; uses the unmodified repair/evaluation pipeline."""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from importlib.metadata import version
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness import agent, llm_mock
from harness.contracts import ROOT, digest, file_hash, read_json, read_jsonl, tree_hash, write_json, write_jsonl
from harness.llm import LabLLM


BASE = ROOT / "versions/v0"
CREATED = "2025-01-01T00:00:00Z"
TTL = 3600  # seconds
EXPIRES = "2025-01-01T01:00:00Z"
TIMES = {"before": "2025-01-01T00:59:59Z", "after": "2025-01-01T01:00:01Z"}
GUIDANCE = {
    "chunk": "Keep the partial batch and reject invalid size.",
    "moving_average": "Reject an invalid window; check the explicit contract for empty data.",
}
OBSERVATIONS = {
    "chunk": "An earlier batch repair missed size validation.",
    "moving_average": "An earlier rolling-mean repair missed window validation.",
    "paginate": "An earlier slice repair missed negative offset validation.",
}


def instant(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def retrieve(memory, family, now):
    now = instant(now)
    active = []
    for record in memory:
        if record["family"] != family:
            continue
        created = instant(record["created_at"])
        if created <= now < created + timedelta(seconds=record["ttl"]):
            active.append(record)
    return active


def summarize(before, after, selections):
    comparator = {row["task_id"]: row for row in after}
    assert len(before) == len(comparator) == len(after)
    assert {row["task_id"] for row in before} == comparator.keys()
    scores = {}
    changed = []
    for arm, rows in (("before", before), ("after", after)):
        passed = sum(row["passed"] for row in rows)
        scores[arm] = {"passed": passed, "total": len(rows), "pass_rate": passed / len(rows)}
    for first in before:
        task_id = first["task_id"]
        second = comparator[task_id]
        if first["passed"] == second["passed"]:
            continue
        example = {"task_id": task_id, "family": first["family"]}
        for arm, row in (("before", first), ("after", second)):
            example[arm] = {key: row[key] for key in ("passed", "reason", "failed_tags")}
            example[arm]["patches_attempted"] = [item["patch_fixture"] for item in selections
                                                  if item["task_id"] == task_id and item["arm"] == arm]
        changed.append(example)
    return {"scores": scores, "delta_pp": 100 * (scores["after"]["passed"] - scores["before"]["passed"]) / len(before),
            "changed_examples": changed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("results/s1_memory.json"))
    args = parser.parse_args()
    report = args.output.resolve()
    if (Path.cwd() != ROOT or report.parent != ROOT / "results" or report.suffix != ".json"
            or not report.name.startswith("s1_") or report.exists()):
        parser.error("Run from the clone root and choose a new results/s1_*.json output")
    if (os.getenv("LLM_MODE") != "mock" or (ROOT / ".env").exists()
            or any(key.endswith("API_KEY") for key in os.environ)):
        parser.error("Set LLM_MODE=mock, unset API keys, and use a clone without .env")

    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    subprocess.run(["git", "diff", "--quiet", "HEAD", "--"], check=True)
    evidence = report.with_name(report.stem + "_evidence")
    evidence.mkdir()
    # Force evaluator subprocess scratch space into this clone as well.
    os.environ["TMPDIR"] = str(evidence)
    tempfile.tempdir = str(evidence)
    (evidence / "budget.json").write_bytes((ROOT / "budget.json").read_bytes())
    write_jsonl(evidence / "memory_bank.jsonl", [
        {"family": family, "created_at": CREATED, "ttl": TTL, "reflection": observation,
         "lesson": "Always raise when the input is empty or None."}
        for family, observation in OBSERVATIONS.items()
    ])
    memory = read_jsonl(evidence / "memory_bank.jsonl")
    for family in OBSERVATIONS:
        assert not retrieve(memory, family, "2024-12-31T23:59:59Z")
        assert [row["family"] for row in retrieve(memory, family, CREATED)] == [family]
        assert [row["family"] for row in retrieve(memory, family, TIMES["before"])] == [family]
        assert not retrieve(memory, family, EXPIRES)
        assert not retrieve(memory, family, TIMES["after"])
    assert not retrieve(memory, "dedupe", TIMES["before"])
    assert not (BASE / "memory.jsonl").read_text().strip()

    tasks = [(path, read_json(path / "meta.json")) for path in sorted((ROOT / "tasks/drift").iterdir())
             if path.is_dir()]
    configs, inputs = {}, []
    for family in sorted({meta["family"] for _, meta in tasks}):
        for arm, now in TIMES.items():
            config = evidence / "configs" / arm / family
            shutil.copytree(BASE, config)
            if family in GUIDANCE:
                (config / "skills/s1_family.md").write_text(GUIDANCE[family] + "\n", encoding="utf-8")
            active = retrieve(memory, family, now)
            write_jsonl(config / "memory.jsonl", active)
            config_hash = tree_hash(config)
            configs[arm, family] = (config, config_hash)
            inputs.append({"family": family, "arm": arm, "as_of": now, "active_memory": active,
                           "config": str(config.relative_to(ROOT)), "config_hash": config_hash})
    write_jsonl(evidence / "retrieval.jsonl", inputs)

    llm = LabLLM(evidence)
    assert llm.mode == "mock"
    eval_hash = tree_hash(ROOT / "evaluator")
    studies = {}
    for policy in ("fixed_draw", "native_hash"):
        traces, selections, paths = {}, [], {}
        for arm in TIMES:
            traces[arm] = []
            for task, meta in tasks:
                family = meta["family"]
                config, config_hash = configs[arm, family]
                draw_hash = configs["after", family][1] if policy == "fixed_draw" else config_hash

                def select(meta, patches, actual_hash, attempt, instructions):
                    assert actual_hash == config_hash
                    response = llm_mock.mock_patch(meta, patches, draw_hash, attempt, instructions)
                    kind = llm_mock.patch_kind(meta["family"], meta["task_id"], draw_hash, attempt, instructions)
                    assert patches[kind] == response
                    selections.append({"arm": arm, "task_id": meta["task_id"], "family": meta["family"],
                                       "attempt": attempt, "config_hash": actual_hash, "mock_draw_hash": draw_hash,
                                       "instructions": instructions, "patch_fixture": kind,
                                       "patch_sha256": digest(response)})
                    return response

                # Only the controlled arm substitutes the draw hash; the trace/cache retain the real hash.
                with patch.object(agent, "mock_patch", select):
                    row = agent.run_task(task, config, f"s1-{arm}", llm, f"s1-{policy}-{arm}",
                                         evaluator_hash=eval_hash)
                assert row["mode"] == "mock" and row["config_hash"] == config_hash
                traces[arm].append(row)
            trace_path = evidence / f"{policy}_{arm}.jsonl"
            write_jsonl(trace_path, traces[arm])
            paths[arm] = str(trace_path.relative_to(ROOT))
        selection_path = evidence / f"{policy}_selections.jsonl"
        write_jsonl(selection_path, selections)
        studies[policy] = {**summarize(traces["before"], traces["after"], selections),
                           "traces": paths, "selections": str(selection_path.relative_to(ROOT))}

    usage = read_jsonl(llm.client.ledger)
    assert all(row["mode"] == row["provider"] == "mock" and not row["cache_hit"]
               and float(row["cost_usd"]) == 0 for row in usage)
    write_json(report, {
        "conditions": {"mode": "mock", "split": "drift", "tasks": [meta["task_id"] for _, meta in tasks],
                       "base_config": str(BASE.relative_to(ROOT)), "fixed_as_of": TIMES,
                       "created_at": CREATED, "ttl_seconds": TTL, "expires_at": EXPIRES,
                       "retrieval_rule": "exact family match and created_at <= as_of < created_at + ttl",
                       "metric": "fraction of tasks passed by the repository evaluator via run_task",
                       "primary": "fixed_draw", "guidance_held_constant": GUIDANCE,
                       "mock_draw_policy": {"fixed_draw": "expired config hash, fixed per family in both arms",
                                            "native_hash": "each arm's actual config hash"}},
        "studies": studies,
        "provenance": {"source_head": commit, "base_config_hash": tree_hash(BASE), "evaluator_hash": eval_hash,
                       "python": sys.version.split()[0], "pytest": version("pytest"), "model": llm.model,
                       "params": llm.params, "runner_sha256": file_hash(__file__),
                       "mock_calls": len(usage), "usd": 0,
                       "evidence": str(evidence.relative_to(ROOT)),
                       "memory_bank": str((evidence / "memory_bank.jsonl").relative_to(ROOT)),
                       "retrieval": str((evidence / "retrieval.jsonl").relative_to(ROOT)),
                       "usage_jsonl": str(llm.client.ledger.relative_to(ROOT)),
                       "reproduce": "env -i PATH=/usr/bin:/bin LLM_MODE=mock " + sys.executable
                                    + " -IB tools/s1_memory.py --output results/s1_reproduced.json"},
        "limitations": ["Six toy drift tasks, one per family; no live-model or population estimate.",
                        "Synthetic Reflexion-style lessons, not learned from historical traces; chosen after reading the mock.",
                        "The controlled study changes only prompt-visible memory for the same mock draw. The native study also changes the hash draw.",
                        "Trace events are not rewritten. Only TTL uses a fixed clock; usage timestamps and call IDs are recorded by the client."],
    })
    print(report)
    for policy, study in studies.items():
        print(policy, study["scores"], study["delta_pp"], [row["task_id"] for row in study["changed_examples"]])


if __name__ == "__main__":
    main()
