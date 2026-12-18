#!/bin/sh
set -eu
export PYTHONDONTWRITEBYTECODE=1
K=experiments/provenance/v32
B=${1:?workflow-smv path}
R=${2:?new directory}
mkdir "$R"
python3 "$K/failure.py" "$R/plan"
for opt in '' --audit;do
    python3 "$K/failure.py" "$R/plan" --binary "$B" --output "$R/first" $opt
done
for opt in '' --audit;do
    python3 "$K/condition.py" "$R/plan" "$R/first" "$R/extra" $opt
done
cmp "$R/extra/report.json" "$K/results.json"
