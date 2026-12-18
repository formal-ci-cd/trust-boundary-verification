#!/bin/sh
set -eu
export PYTHONDONTWRITEBYTECODE=1
U=experiments/provenance/v36
B=${1:?binary}
mkdir "${2:?new destination}"
O=$(cd "$2" && pwd)
python3 "$U/order.py" "$O/plan"
python3 "$U/selector.py" "$B" "$O"
for mode in '' --audit; do
    python3 "$U/order.py" "$O/plan" --binary "$B" --out "$O/current" --previous "$U/previous" $mode
done
cmp "$U/results.json" "$O/current/results.json"
for mode in '' --audit;do
    python3 "$U/rights.py" "$O" "$O/rights" $mode
done
