#!/bin/sh
# Offline, synthetic cases. Use an unused destination and the archived v75 run.
set -eu
export PYTHONDONTWRITEBYTECODE=1
V=experiments/provenance
A=$V/v76
B=${1:?absolute binary path}
P=$(cd "${2:?archived v75 root}" && pwd)
test -x "$B" && test -x "$A/compile.py" || exit 1
mkdir "${3:?new directory}"
D=$(cd "$3" && pwd)
python3 "$V/v49/design.py" "$D/input49"
python3 "$V/v56/design56.py" "$D/input56"
for phase in '' --audit; do
    python3 "$V/v49/run.py" "$B" "$D/input49" "$D/small49" --small --workers 10 $phase
    python3 "$V/v56/check56.py" "$B" "$D/input56" "$D/small56" --small --workers 10 $phase
    for mode in open finite; do
        python3 "$A/recheck.py" "$B" "$P" "$D/eval" "$mode" pilot $phase
    done
done
for phase in '' --audit; do
    python3 "$V/v49/run.py" "$B" "$D/input49" "$D/grid49" --workers 16 $phase
    python3 "$V/v56/check56.py" "$B" "$D/input56" "$D/grid56" --workers 10 $phase
    for mode in open finite; do
        for group in disjoint grid75 extended; do
            python3 "$A/recheck.py" "$B" "$P" "$D/eval" "$mode" "$group" $phase
        done
    done
done
for phase in '' --audit; do
    python3 "$A/values.py" "$P" "$D/eval" --workers 10 $phase
done
python3 "$V/v49/aggregate.py" "$D/grid49" "$D/aggregate49.json"
python3 "$V/v3/product_rebuild.py" "$B" "$D/paired"
python3 "$V/v18/policy.py" "$B" "$D/paired" "$D/policy" --strict --workers 6
python3 "$A/report.py" "$D" "$P" "$B"
python3 "$A/alignment.py" "$D" "$P"
mkdir "$D/full"
for k in artifact-step-full-pr-contents-keep-free-ok-blue-red-sym artifact-step-independent-pr-contents-keep-direct-ok-blue-blue-sym; do
    "$B" verify "$D/eval/finite/grid75/$k/target.smv" --dynamic-reordering --timeout 120 --log "$D/full/$k.log" > "$D/full/$k.json"
done
python3 "$A/examples.py" "$D"
