"""Adapt the fresh S2 ledger's cost field for the locked report function."""
import os
import sys
from decimal import Decimal
from pathlib import Path

import s2_experiment as experiment


read_jsonl = experiment.read_jsonl
write = experiment.write


def read_with_cost(path):
    rows = read_jsonl(path)
    if path == experiment.RESULTS / "llm_usage.jsonl":
        return [{**row, "usd": Decimal(row["cost_usd"])} for row in rows]
    return rows


def write_with_provenance(path, data):
    data["report_adapter"] = {"path": "s2_report.py", "sha256": experiment.file_hash(__file__),
                              "purpose": "Read cost_usd for the report's zero-cost check; no reevaluation."}
    write(path, data)


if __name__ == "__main__":
    experiment.require(Path.cwd() == experiment.ROOT and os.environ.get("LLM_MODE") == "mock",
                       "Run from the isolated clone in mock mode")
    experiment.read_jsonl = read_with_cost
    experiment.write = write_with_provenance
    experiment.report(sys.argv[1])
