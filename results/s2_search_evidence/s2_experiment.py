"""Lock, run, and summarize the isolated S2 experiment."""
import json
import os
import subprocess
import sys
from pathlib import Path

from harness.contracts import atomic_text, file_hash, read_json, read_jsonl, tree_hash, utc_now


ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
LOCK = RESULTS / "s2_lock.json"
SELECTION = RESULTS / "s2_selection.json"
SIMULATION = RESULTS / "s2_simulation.json"
REPORT = RESULTS / "s2_search.json"
BASE = ROOT / "versions/v0"
DESIGNS = {
    "s2-01-guards": ["chunk", "paginate"],
    "s2-02-dedupe": ["dedupe"],
    "s2-03-window": ["moving-average"],
    "s2-04-three-clusters": ["chunk", "dedupe", "moving-average"],
    "s2-05-contract-matrix": ["normalize-name", "parse-ts", "round-money", "merge-config"],
}
RULE = "Largest val evaluator pass count out of 40; ties go to the lexicographically smallest candidate ID. No val_b score enters selection."


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def write(path, data):
    require(not path.exists(), f"Refusing to overwrite {path}")
    atomic_text(path, json.dumps(data, indent=2, sort_keys=True) + "\n")


def rel(path):
    return str(path.relative_to(ROOT))


def git_head():
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()


def inventory():
    entries = []
    base_files = {rel(p).removeprefix("versions/v0/"): file_hash(p)
                  for p in BASE.rglob("*") if p.is_file()}
    for name, families in DESIGNS.items():
        config = ROOT / "candidates" / name
        files = {str(p.relative_to(config)): file_hash(p)
                 for p in config.rglob("*") if p.is_file()}
        changed = sorted(k for k in base_files.keys() | files.keys()
                         if base_files.get(k) != files.get(k))
        require(changed == ["system_prompt.md"], f"Not a prompt-only variant: {name}")
        issues = sorted(rel(p) for f in families for p in ROOT.glob(f"tasks/dev/dev-{f}-*/issue.md"))
        entries.append({"version": name, "config_path": rel(config), "config_hash": tree_hash(config),
                        "prompt_sha256": files["system_prompt.md"], "changed_files": changed,
                        "dev_issue_sources": issues})
    require(len({c["prompt_sha256"] for c in entries}) == 5, "Prompts must be distinct")
    return entries


def lock():
    require(not list(RESULTS.glob("s2_*")), "Existing experiment outputs")
    require(not (RESULTS / "llm_usage.jsonl").exists(), "Inherited ledger must be removed")
    sources = ["docs/STRETCH.md", "docs/CONTRACTS.md", "results/failure_clusters.json",
               "tasks/dev/dev-chunk-50ce085b3a/tests/test_visible.py",
               "tasks/dev/dev-dedupe-0ca8583033/src/minilib.py",
               "tasks/dev/dev-moving-average-67f4d2b7bd/src/minilib.py"]
    entries = inventory()
    sources = sorted(set(sources).union(*(c["dev_issue_sources"] for c in entries)))
    write(LOCK, {"locked_at_utc": utc_now(), "git_head": git_head(), "mode": "mock",
                 "python": sys.executable, "python_version": sys.version.split()[0],
                 "base_version": "v0", "base_config_hash": tree_hash(BASE),
                 "config_hash_method": "harness.contracts.tree_hash (canonical file SHA-256 map)",
                 "selection_rule": RULE, "evaluation_order": list(DESIGNS),
                 "expected_tasks": {"val": 40, "val_b": 20}, "candidates": entries,
                 "dev_evidence_and_spec_sha256": {p: file_hash(ROOT / p) for p in sources},
                 "tool_sha256": {p: file_hash(ROOT / p) for p in (
                     "tools/eval_split.py", "tools/winners_curse.py", "s2_experiment.py")}})
    LOCK.chmod(0o444)
    for candidate in entries:
        for path in (ROOT / candidate["config_path"]).rglob("*"):
            if path.is_file():
                path.chmod(0o444)
    print(f"Locked {LOCK} SHA-256 {file_hash(LOCK)}", flush=True)


def verify_lock(expected):
    require(file_hash(LOCK) == expected, "Lock SHA-256 mismatch")
    data = read_json(LOCK)
    require(data["candidates"] == inventory() and data["base_config_hash"] == tree_hash(BASE),
            "Config contents changed since lock")
    require(data["git_head"] == git_head() and data["python"] == sys.executable
            and data["selection_rule"] == RULE and data["evaluation_order"] == list(DESIGNS),
            "Execution settings differ from lock")
    for path, sha in data["tool_sha256"].items():
        require(file_hash(ROOT / path) == sha, f"Tool changed: {path}")
    return data


def score(candidate, split, expected_tasks, run=False):
    name = candidate["version"]
    path = RESULTS / f"s2_{split}_{name}.jsonl"
    command = [sys.executable, "tools/eval_split.py", "--split", split,
               "--config", candidate["config_path"], "--out", rel(path)]
    if run:
        require(not path.exists(), f"Already evaluated: {path}")
        subprocess.run(command, cwd=ROOT, check=True)
    rows = read_jsonl(path)
    require(len(rows) == expected_tasks == len({row["task_id"] for row in rows}),
            f"Wrong task count: {path}")
    require(all(row["version"] == name and row["config_hash"] == candidate["config_hash"]
                and row["split"] == split and row["mode"] == "mock"
                and type(row["passed"]) is bool and type(row["critical"]) is bool for row in rows),
            f"Unexpected trace provenance: {path}")
    metadata = {key: sorted({row[key] for row in rows}) for key in ("run_id", "model", "evaluator_hash", "budget_hash")}
    require(all(len(values) == 1 for values in metadata.values()), f"Mixed trace provenance: {path}")
    passed = sum(row["passed"] for row in rows)
    return {"version": name, "config_hash": candidate["config_hash"], "split": split,
            "passed": passed, "total": len(rows), "pass_rate": passed / len(rows),
            "critical": sum(row["critical"] for row in rows), "trace_path": rel(path),
            "trace_sha256": file_hash(path), "command": command,
            **{k: v[0] for k, v in metadata.items()}}


def evaluate(expected):
    data = verify_lock(expected)
    val = [score(c, "val", data["expected_tasks"]["val"], run=True) for c in data["candidates"]]
    require(len({frozenset(r["task_id"] for r in read_jsonl(ROOT / v["trace_path"])) for v in val}) == 1,
            "Candidates were evaluated on different val tasks")
    selected = min(val, key=lambda row: (-row["passed"], row["version"]))
    write(SELECTION, {"selected_at_utc": utc_now(), "lock_sha256": expected, "val_scores": val,
                      "winner": selected["version"], "selection_rule": RULE})
    verify_lock(expected)
    winner = next(c for c in data["candidates"] if c["version"] == selected["version"])
    score(winner, "val_b", data["expected_tasks"]["val_b"], run=True)
    result = subprocess.check_output([sys.executable, "tools/winners_curse.py"], cwd=ROOT, text=True)
    write(SIMULATION, json.loads(result))
    print(result, end="", flush=True)


def report(expected):
    data = verify_lock(expected)
    selection = read_json(SELECTION)
    val = [score(c, "val", data["expected_tasks"]["val"]) for c in data["candidates"]]
    selected = min(val, key=lambda row: (-row["passed"], row["version"]))
    require(selection["lock_sha256"] == expected and selection["val_scores"] == val
            and selection["winner"] == selected["version"], "Selection no longer matches the traces")
    winner = next(c for c in data["candidates"] if c["version"] == selection["winner"])
    val_b = score(winner, "val_b", data["expected_tasks"]["val_b"])
    require(list(RESULTS.glob("s2_val_b_*.jsonl")) == [ROOT / val_b["trace_path"]],
            "Only the winner should have a val_b trace")
    require(not ({row["task_id"] for row in read_jsonl(ROOT / selected["trace_path"])}
                 & {row["task_id"] for row in read_jsonl(ROOT / val_b["trace_path"])}),
            "The val and val_b task IDs overlap")
    simulation = read_json(SIMULATION)
    ledger = RESULTS / "llm_usage.jsonl"
    usage = read_jsonl(ledger)
    run_ids = {row["run_id"] for row in [*val, val_b]}
    require(usage and {row["run_id"] for row in usage} == run_ids
            and all(row["mode"] == "mock" and row["usd"] == 0 for row in usage),
            "Ledger is not exclusive to zero-cost S2 runs")
    write(REPORT, {"schema_version": 1, "completed_at_utc": utc_now(), "workspace": str(ROOT),
                   "provenance": data, "lock_path": rel(LOCK), "lock_sha256": expected,
                   "selection_rule": RULE, "selection_record_path": rel(SELECTION),
                   "selection_record_sha256": file_hash(SELECTION),
                   "val_scores": val, "winner": selected["version"], "selected_val_b": val_b,
                   "val_minus_val_b_pp": round(100 * (selected["pass_rate"] - val_b["pass_rate"]), 10),
                   "simulation": {**simulation, "seed": 2311, "candidates": 5, "tasks": 40,
                                  "selection_optimism_pp": round(100 * (simulation["mean_best"] - simulation["true_rate"]), 10),
                                  "command": [sys.executable, "tools/winners_curse.py"],
                                  "output_path": rel(SIMULATION), "output_sha256": file_hash(SIMULATION)},
                   "ledger": {"path": rel(ledger), "sha256": file_hash(ledger), "rows": len(usage),
                              "mode": "mock", "usd": 0, "inherited_clone_ledger_cleared": True},
                   "scope": "Dev evidence and specifications only for prompt design; no val tuning or examination of mock internals, patches, or hidden tests. No root changes or commits."})
    print(REPORT)


if __name__ == "__main__":
    require(Path.cwd() == ROOT and not (ROOT / ".env").exists(), "Run from isolated clone without .env")
    require(os.environ.get("LLM_MODE") == "mock" and not any(
        k.endswith("_API_KEY") and v for k, v in os.environ.items()), "Use mock with no API keys")
    action, *args = sys.argv[1:]
    {"lock": lock, "evaluate": evaluate, "report": report}[action](*args)
