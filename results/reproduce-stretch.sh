#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 2 || ( $1 != s1 && $1 != s2 ) ]]; then
    printf 'Usage: bash results/reproduce-stretch.sh {s1|s2} /path/to/venv/bin/python\n' >&2
    exit 2
fi

experiment=$1
python=$(command -v "$2")
[[ $python = /* ]] || python="$PWD/$python"
evidence=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
core=b941d9285f9274dc2de71eb113c0c737f88c5edc
work=$(mktemp -d "${TMPDIR:-/tmp}/t3d23-${experiment}.XXXXXXXX")
printf 'Isolated workspace: %s\n' "$work/checkout"
git clone --quiet --revision="$core" -- "$evidence/.." "$work/checkout"
cd -- "$work/checkout"

mock() {
    env -i "PATH=$PATH" LLM_MODE=mock "$python" -B "$@"
}

if [[ $experiment == s1 ]]; then
    cp -- "$evidence/s1_memory_evidence/s1_memory.py" tools/
    mock tools/s1_memory.py --output results/s1_reproduced.json
else
    cp -R -- "$evidence/s2_search_evidence/candidates/"s2-* candidates/
    cp -- "$evidence/s2_search_evidence/"s2_{experiment,report}.py .
    mv -- results/llm_usage.jsonl "$work/core-usage.jsonl"
    mock s2_experiment.py lock
    hash=$(sha256sum results/s2_lock.json)
    hash=${hash%% *}
    mock s2_experiment.py evaluate "$hash"
    mock s2_report.py "$hash"
fi
