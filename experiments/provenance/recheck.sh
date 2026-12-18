#!/bin/sh
# From the repository root, use a fresh directory for all generated data.
# Closed synthetic tests only. No workflow execution, remote services or real cases.
set -eu
export PYTHONDONTWRITEBYTECODE=1
ulimit -s 65520
mkdir "${1:?new output folder}"
OUT=$(cd "$1" && pwd)
V=experiments/provenance
run_phase() {
    phase=$1
    shift
    echo "start $phase"
    if "$@" > "$OUT/$phase.log" 2>&1; then
        echo "ok $phase"
    else
        tail -20 "$OUT/$phase.log" >&2
        return 1
    fi
}
run_phase ballots python3 "$V/v29/test_ballots.py"
run_phase mini-series sh "$V/v28/repro.sh" "$OUT/early"
B="$OUT/early/base/target/release/workflow-smv"
run_phase resave sh "$V/v30/repro.sh" "$B" "$OUT/resave"
run_phase failure sh "$V/v32/repro.sh" "$B" "$OUT/failure"
E=$V/v33
run_phase design python3 "$E/relation.py" "$OUT/design"
run_phase relation python3 "$E/relation.py" "$OUT/design" --binary "$B" --dest "$OUT/relation"
run_phase relation-audit python3 "$E/relation.py" "$OUT/design" --binary "$B" --dest "$OUT/relation" --audit
cmp "$E/results.json" "$OUT/relation/summary.json"
run_phase order sh "$V/v35/repro.sh" "$B" "$OUT/order"
run_phase delivery sh "$V/v36/repro.sh" "$B" "$OUT/delivery"
echo "all synthetic comparisons passed"
