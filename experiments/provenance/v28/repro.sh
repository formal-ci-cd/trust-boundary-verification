#!/bin/sh
# Rerun small synthetic contrasts on a single build before any archived cases.
set -eu
export PYTHONDONTWRITEBYTECODE=1
ulimit -s 65520
V=experiments/provenance
D=${1:?new output path}
mkdir "$D"
D=$(cd "$D" && pwd)
sh "$V/v18/repro.sh" "$D/base" > "$D/base.log" 2>&1
B="$D/base/target/release/workflow-smv"
echo mini
sh "$V/v19/repro.sh" "$D/flow" "$B" > "$D/flow.log" 2>&1
echo flow
python3 "$V/v3/product_rebuild.py" "$B" "$D/pairs" > "$D/value.log" 2>&1
python3 "$V/v18/policy.py" "$B" "$D/pairs" "$D/strict" --strict >> "$D/value.log" 2>&1
cmp "$D/strict/summary.json" "$V/v18/policy.json"
echo value
sh "$V/v21/repro.sh" "$D/control" "$B" > "$D/control.log" 2>&1
echo control
python3 "$V/v27/mini.py" "$B" "$D/changed" > "$D/changed.log" 2>&1
cmp "$V/v27/mini.json" "$D/changed/summary.json"
python3 "$V/v27/guards.py" "$D/changed" "$D" "$D/guards.json" --synthetic >> "$D/changed.log" 2>&1
cmp "$V/v27/mini-guards.json" "$D/guards.json"
echo changed
if test "$#" -lt 3;then exit 0;fi
S=$2
I=$3
sh "$V/v24/repro.sh" "$B" "$S" "$I" "$D/windows" > "$D/windows.log" 2>&1
echo windows
for option in '' --audit;do
    python3 "$V/v26/cache.py" "$B" "$S" "$D/windows/windows" "$D/residuals" --complete-prefix $option >> "$D/residuals.log" 2>&1
done
cmp "$V/v26/results.json" "$D/residuals/summary.json"
echo residuals
python3 "$V/v28/stability.py" "$B" "$S" "$D/stability"
python3 "$V/v28/stability.py" "$B" "$S" "$D/stability" --audit
echo stability
