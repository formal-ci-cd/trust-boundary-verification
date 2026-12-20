#!/bin/sh
# Synthetic compiler inputs only. Neither workflows nor payloads are run.
set -eu
export PYTHONDONTWRITEBYTECODE=1
V=experiments/provenance
A=$V/v75
B=${1:?absolute binary path}
mkdir "${2:?unused output directory}"
D=$(cd "$2" && pwd)
python3 "$V/v49/design.py" "$D/input49"
python3 "$V/v56/design56.py" "$D/input56"
python3 "$A/design.py" "$D/input75"
python3 "$A/follow.py" "$D/input75" "$D/follow"
python3 "$A/disjoint.py" "$D/input75" "$D/negative"
for arg in '' --audit; do
    python3 "$V/v49/run.py" "$B" "$D/input49" "$D/small49" --small --workers 10 $arg
    python3 "$V/v56/check56.py" "$B" "$D/input56" "$D/small56" --small --workers 10 $arg
    python3 "$A/check.py" "$B" "$D/input75" "$D/pilot" --pilot $arg
done
for arg in '' --audit; do
    python3 "$V/v49/run.py" "$B" "$D/input49" "$D/grid49" --workers 10 $arg
    python3 "$V/v56/check56.py" "$B" "$D/input56" "$D/grid56" --workers 10 $arg
    python3 "$A/check.py" "$B" "$D/input75" "$D/grid75" $arg
    python3 "$A/check.py" "$B" "$D/follow" "$D/extended" --follow $arg
    python3 "$A/disjoint.py" "$D/negative" "$D/disjoint" --binary "$B" $arg
done
python3 "$V/v49/aggregate.py" "$D/grid49" "$D/aggregate49.json"
python3 "$V/v3/product_rebuild.py" "$B" "$D/paired"
python3 "$V/v18/policy.py" "$B" "$D/paired" "$D/policy" --strict --workers 6
python3 "$A/evaluate.py" "$D"
python3 "$A/examples.py" "$D"
