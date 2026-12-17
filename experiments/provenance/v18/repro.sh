#!/bin/sh
set -eu
export PYTHONDONTWRITEBYTECODE=1
E=experiments/provenance/v18
V=experiments/provenance/v16
mkdir "${1:?new output directory required}"
D=$(cd "$1" && pwd)
B="$D/target/release/workflow-smv"
CARGO_TARGET_DIR="$D/target" cargo build --offline --locked --release
python3 "$E/mini.py" "$D/plan"
python3 "$E/mini.py" "$D/plan" --pin ae7006dc091bd3b6ae634b6792d4df9cfd4fc3d131632569348d8454fdbbd066 --binary "$B" --output "$D/mini"
cmp "$E/mini.json" "$D/mini/summary.json"
python3 "$E/mini.py" "$D/plan" --pin ae7006dc091bd3b6ae634b6792d4df9cfd4fc3d131632569348d8454fdbbd066 --binary "$B" --output "$D/paths" --per-path
cmp "$E/mini.json" "$D/paths/summary.json"
if test "$#" -lt 2; then exit 0; fi
ulimit -s 65520
python3 "$V/scan.py" "$B" "$D/base" assume-upload-input --flatten
python3 "$E/cohort.py" "$B" "$D/base" "$D/cohort"
cmp "$E/cohort.json" "$D/cohort/summary.json"
python3 "$E/layouts.py" "$B" "$D/cohort" "$2" "$D/layout"
cmp "$E/layouts.json" "$D/layout/summary.json"
