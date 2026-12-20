#!/bin/sh
# Optional snapshot-only replay. No Action, workflow or external command from YAML is run.
set -eu
export PYTHONDONTWRITEBYTECODE=1
V=experiments/provenance
B=${1:?absolute binary path}
S=${2:?dataset71/dataset}
T=${3:?stage73/result}
P=${4:?stage74/final}
D=${5:?new output directory}
mkdir "$D"
for mode in static query producer external; do
    for phase in '' --audit; do
        python3 "$V/v74/run_modes.py" "$B" "$S" "$D/$mode" "$mode" $phase
    done
done
python3 "$V/v74/compare_sites.py" "$S" "$T" "$D"
python3 "$V/v76/structure.py" "$P" "$D"
