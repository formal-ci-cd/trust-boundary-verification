#!/bin/sh
# Supply a current workflow-smv and a new (nonexistent) work directory.
set -eu
export PYTHONDONTWRITEBYTECODE=1
S=experiments/provenance/v4
B=$1
W=$2
mkdir "$W"
python3 "$S"/fixtures.py "$W"/fixtures
python3 "$S"/layout.py "$W"/layout
python3 "$S"/controls.py "$B" "$W"/controls
for engine in bdd sat; do
    python3 "$S"/probe.py "$B" "$W"/fixtures "$W"/"$engine" "$engine" placement
    python3 "$S"/layout.py "$B" "$W"/layout "$W"/layout-"$engine" "$engine"
done
python3 "$S"/audit.py "$W"/fixtures "$W"/bdd "$W"/sat
python3 "$S"/compare_layout.py "$W"/layout "$W"/layout-bdd "$W"/layout-sat
