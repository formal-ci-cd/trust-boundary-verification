#!/bin/sh
set -eu
export PYTHONDONTWRITEBYTECODE=1
V=experiments/provenance
mkdir "${2:?new destination required}"
OUT=$(cd "$2" && pwd)
python3 "$V/v19/grid.py" "$OUT/source"
python3 "$V/v19/scale.py" "${1:?path to workflow-smv}" "$OUT/source" "$OUT/scale"
for mode in '' --audit;do
    python3 "$V/v37/factors.py" "$OUT/scale" "$OUT/trials" $mode
done
