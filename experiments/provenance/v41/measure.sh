#!/bin/sh
# Closed controls first. No workflows or action code are executed.
set -eu
export PYTHONDONTWRITEBYTECODE=1
ulimit -s 65520
B=${1:?workflow-smv}
mkdir "${2:?new output path}"
D=$(cd "$2" && pwd)
V=experiments/provenance
python3 "$V/v40/controls.py" "$B" "$D/mini"
if test "${3:-}" = --mini;then exit 0;fi
python3 "$V/v16/scan.py" "$B" "$D/base" assume-upload-input --flatten --workers 2
sh "$V/v40/extract.sh" "$D"
ruby "$V/v40/features.rb" "$D/base" > "$D/fields.jsonl"
python3 "$V/v40/tally.py" "$D" "$D/table"
python3 "$V/v41/delta.py" outputs/provenance-v40 "$D" "$D/delta.json"
