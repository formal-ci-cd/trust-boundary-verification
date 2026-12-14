#!/bin/bash
# Read saved runs only. Write to a new destination and never replace a prior log.
set -euo pipefail
n=experiments/stage4/overnight
a=experiments/stage4/assurance
e=experiments/public-cases/registry/evaluation
w=${1:-outputs/overnight-5cd0c19-20261214T1422Z}
out=${2:-$(mktemp -d)/audit}
prev=${3:-outputs/assurance-5eecbcd}
prior=${4:-outputs/xeon-recheck-20261214T1420Z}
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$n:$e:$a"
mkdir "$out"
python3 "$n/test_overnight.py"
python3 "$a/legacy.py" "$w/legacy"
cmp "$w/legacy/full-context/index.json" "$prev/full-context/index.json"
python3 "$a/matrix_audit.py" "$w" "$out/rechecked-grid.json" gridfinal
python3 "$e/boundary_audit.py" outputs/registry-eval-f8bd432/packet "$w/public-results-raw/run" "$out/public.csv"
cmp "$out/public.csv" "$e/boundary-witness.csv"
cmp "$w/public-results-raw/run/results.csv" "$e/boundary-results.csv"
python3 "$n/inspect_shell.py" "$w" "$out/shell.csv"
python3 "$n/inspect_results.py" "$w" "$out/verified.csv"
cmp "$out/verified.csv" "$w/verified.csv"
python3 "$n/inspect_auto.py" "$prev" "$w" "$out/automatic.csv"
python3 "$n/inspect_auto.py" "$prev" "$w" "$out/expanded.csv" expanded
python3 "$n/inspect_cache.py" "$w" "$out/cache-results.csv"
cmp "$out/cache-results.csv" "$w/cache-results.csv"
python3 "$n/inspect_post.py" "$w" "$out/post-results.csv"
python3 "$n/inspect_long.py" "$prev" "$w" context "$out/ctl-finished.csv"
python3 "$n/inspect_long.py" "$prev" "$w" bdd "$out/bdd-finished.csv"
python3 "$n/inspect_long.py" "$prior" "$w" retry "$out/retry-finished.csv"
python3 "$n/state_bounds.py" "$prev" "$w" "$out/bounds.csv"
python3 "$n/report_depth.py" "$w" "$w/depth-report" "$out/depth.csv"
for reference in "$n"/results/*; do
    cmp "$reference" "$out/${reference##*/}"
done
echo "validated $out"
