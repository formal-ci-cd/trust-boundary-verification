#!/bin/sh
# Run from the repo root in the same offline environment with v76's files in place.
set -eu
export PYTHONDONTWRITEBYTECODE=1
B=${1:?absolute binary path}
F=${2:?absolute v76 oss path}
D=${3:?absolute destination path}
A=experiments/provenance/v77
case "${4:-run}" in
run) mkdir "$D"; phases="run audit";;
audit) phases="audit";;
*) exit 2;;
esac
for phase in $phases; do
 flag=""
 if test "$phase" = audit;then flag=--audit;fi
 for mode in pilot sat backward;do
  python3 "$A/receipt77.py" "$F" "$D" "$mode" --workers 14 $flag
 done
 python3 "$A/sites.py" "$B" "$F" "$D" $flag
 python3 "$A/guards.py" "$F" "$D"
 for mode in induction short free;do
  python3 "$A/supplement.py" "$F" "$D" "$mode" $flag
 done
 python3 "$A/retry.py" "$F" "$D" $flag
 for mode in sat backward short;do
  python3 "$A/reads.py" "$D" "$mode" $flag
 done
 python3 "$A/members.py" "$B" "$F" "$D" $flag
 python3 "$A/marked.py" "$D" $flag
 python3 "$A/controls.py" "$B" "$D/calibration" $flag
 python3 "$A/summary.py" "$F" "$D"
 python3 "$A/coverage.py" "$D"
 python3 "$A/memory.py" "$D" $flag
done
