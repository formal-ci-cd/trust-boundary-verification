#!/bin/sh
set -eu
export PYTHONDONTWRITEBYTECODE=1
B=${1:?absolute workflow-smv}
D=${2:?unused destination}
A=experiments/provenance/v81
mkdir "$D"
python3 "$A/cases81.py" "$D/plan.json"
for opt in --small '' ; do
    for phase in '' --audit; do
        python3 "$A/batch81.py" "$B" "$D" $opt $phase --workers 14
    done
    for phase in '' --audit; do
        python3 "$A/full81.py" "$B" "$D" $opt $phase
    done
done
python3 "$A/deletion.py" "$B" "$D" --freeze
for opt in --small '' ; do
    for phase in '' --audit; do
        python3 "$A/deletion.py" "$B" "$D" --pin bb0cc1e512a557faad4ee9ba54dff5d8c7ca5b4102a50c57fa817c8575d6ff8a $opt $phase
    done
done
python3 "$A/summary81.py" "$D"
