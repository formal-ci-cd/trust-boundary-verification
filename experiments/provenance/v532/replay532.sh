#!/bin/sh
# Run at the repository root. All source texts, SMV files and reviewer IDs stay in outputs.
set -eu
umask 077
ulimit -s 49152
export PYTHONDONTWRITEBYTECODE=1
W=${2:?usage: sh experiments/provenance/v532/replay532.sh BINARY outputs/NEW_DIRECTORY}
test "$(dirname "$W")" = outputs
mkdir "$W"
cp "$1" "$W/workflow-smv"
V=experiments/provenance
S=outputs/provenance-v71/dataset
python3 -B "$V/v71/verify.py" --dataset "$S"
for audit in '' --audit; do
  python3 -B "$V/v153/roots153.py" "$W/workflow-smv" "$S" outputs/provenance-v76/inputs.csv "$W/roots" $audit
done
for run in pairs-fixed pairs-repeat; do
  python3 -B "$V/v532/audit532.py" "$W" "$W/$run"
done
python3 -B "$V/v532/verify532.py" "$W/pairs-fixed" "$W/pairs-repeat"
python3 -B "$V/v532/ballot532.py" "$W"
cmp "$W/reviewer-A.csv" "$V/v532/ballot.csv"
cmp "$W/reviewer-B.csv" "$V/v532/ballot.csv"
