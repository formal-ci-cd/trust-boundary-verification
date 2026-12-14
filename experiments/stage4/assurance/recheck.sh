#!/bin/bash
# Recalculate from existing raw logs plus local compiler. The check destination must be new.
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
a=experiments/stage4/assurance
e=experiments/public-cases/registry/evaluation
w=${1:-outputs/assurance-5eecbcd}
out=${2:-$(mktemp -d)/checks}
mkdir "$out"
bin=${3:-target/debug/workflow-smv}
python3 "$a/test_assurance.py"
python3 "$a/legacy.py" "$w/legacy4"
cmp "$w/legacy4/full-context/index.json" "$w/full-context/index.json"
python3 "$a/audit.py" "$w" "$out/first-audit.csv"
python3 "$a/verify_scope.py" "$bin" "$w" "$out/scoped.csv"
python3 "$a/paired_audit.py" "$w" "$out/paired.csv"
python3 "$a/matrix_audit.py" "$w" "$out/grid-final.json" grid1 grid2 grid3
python3 "$a/matrix_audit.py" "$w" "$out/grid-latest.json" grid3 grid4
python3 "$e/boundary_audit.py" outputs/registry-eval-f8bd432/packet "$w/baseline4/run" "$out/pinned.csv"
cmp "$w/baseline4/run/results.csv" "$e/boundary-results.csv"
cmp "$out/pinned.csv" "$e/boundary-witness.csv"
python3 "$a/contracts.py" "$w/baseline4/run" "$out/contracts.json"
python3 "$a/metadata.py" "$bin" outputs/registry-eval-f8bd432/packet "$out/run"
cmp "$a/results/metadata.csv" "$out/run/metadata.csv"
for f in first-audit.csv scoped.csv paired.csv contracts.json grid-final.json grid-latest.json; do
    cmp "$out/$f" "$a/results/$f"
done
echo "validated $out"
