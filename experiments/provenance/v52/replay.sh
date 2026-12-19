#!/bin/sh
set -eu
V=experiments/provenance
export PYTHONDONTWRITEBYTECODE=1
B=${1:?binary}
SRC=$(cd "${2:?pinned bundle}" && pwd)
mkdir "${3:?new output folder}"
D=$(cd "$3" && pwd)
for flag in '' --audit; do
    python3 "$V/v52/replay.py" "$B" "$SRC" "$D/legacy" $flag
done
sh "$V/v35/repro.sh" "$B" "$D/pairs"
cp -R "$SRC"/static/. "$D/pairs/task/static/"
python3 "$V/v35/measure.py" "$B" "$D/pairs/task" "$D/pairs/results" --audit --compare "$D/compare"
cmp "$V/v35/comparison.json" "$D/compare/total.json"
cmp "$V/v35/pairs.json" "$D/compare/pairs.json"
echo 'Fixed scanner reports checked'
