#!/bin/sh
set -eu
export PYTHONDONTWRITEBYTECODE=1
ulimit -s 65520
A=experiments/provenance/v41
B=${1:?workflow-smv}
mkdir "${2:?new output directory}"
D=$(cd "$2" && pwd)
python3 "$A/check.py"
python3 "$A/demo.py" "$B" "$D/example"
sh "$A/measure.sh" "$B" "$D/small" --mini
cmp "$D/small/mini/summary.json" "$A/controls.json"
for mode in '' --audit; do
    python3 "$A/l2.py" "$B" "$D/fixtures" "$D/queries" $mode
done
cmp "$D/queries/summary.json" "$A/l2.json"
if test "${3:-}" = --mini;then exit 0;fi
python3 "$A/verify_setup.py" outputs/setup-cache-2026-12-03/sources > "$D/setup-sources.json"
cmp "$D/setup-sources.json" "$A/setup-sources.json"
sh "$A/measure.sh" "$B" "$D/current"
cmp "$D/current/mini/summary.json" "$A/controls.json"
cmp "$D/current/delta.json" "$A/delta.json"
cmp "$D/current/table/summary.json" "$A/summary.json"
echo 'All published aggregates reproduced.'
