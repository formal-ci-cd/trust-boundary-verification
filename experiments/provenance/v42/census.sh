#!/bin/sh
# Reuse only the frozen lexical tables. tally.py checks the input digest and index per row.
set -eu
export PYTHONDONTWRITEBYTECODE=1
V=experiments/provenance
B=${1:?workflow-smv}
D=${2:?new directory}
OLD=${3:?v41 census with dev.jsonl confirm.jsonl fields.jsonl}
mkdir "$D"
for part in dev confirm fields; do
    cp "$OLD/$part.jsonl" "$D/"
done
python3 "$V/v16/scan.py" "$B" "$D/base" assume-upload-input --flatten --workers "${WORKERS:-12}"
python3 "$V/v40/tally.py" "$D" "$D/table"
