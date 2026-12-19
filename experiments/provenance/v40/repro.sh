#!/bin/sh
# Input directories are the archived samples, opened locally and never executed.
set -eu
export PYTHONDONTWRITEBYTECODE=1
ulimit -s 65520
A=experiments/provenance/v40
B=${1:?path to workflow-smv}
mkdir "${2:?new destination}"
F=$(cd "$2" && pwd)
python3 "$A/controls.py" "$B" "$F/mini"
cmp "$A/controls.json" "$F/mini/summary.json"
if test "${3:-}" = --mini;then exit 0;fi
python3 experiments/provenance/v16/scan.py "$B" "$F/base" assume-upload-input --flatten --workers 2
sh "$A/extract.sh" "$F"
ruby "$A/features.rb" "$F/base" > "$F/fields.jsonl"
python3 "$A/tally.py" "$F" "$F/table"
cmp "$A/summary.json" "$F/table/summary.json"
python3 "$A/audit.py" "$F" "$F/audit.json"
cmp "$A/audit.json" "$F/audit.json"
