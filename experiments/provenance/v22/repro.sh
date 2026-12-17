#!/bin/sh
set -eu
ulimit -s 65520
export PYTHONDONTWRITEBYTECODE=1
E=experiments/provenance/v22
U=experiments/provenance/v23
S=${1:?v18 directory}
H=${2:?v18 transition evidence}
T=${3:?new destination}
PIN=bd0e2b0ececbb361e18c22a0e2f93168861e076571f81d4f28928ea431804771
mkdir "$T"
python3 "$E/flip.py" "$S" "$H" "$T/selection.json"
run_flip(){
    directory=$1
    shift
    python3 "$E/flip.py" "$S" "$H" "$T/$directory" --plan "$T/selection.json" --pin "$PIN" "$@"
}
run_flip positive --only free/dev-408 free/confirm-313
run_flip negative --negative --only free/dev-408 free/confirm-313
set -- $(python3 -c 'import json,sys
for key in json.load(open(sys.argv[1])):
    if key!="free/dev-238": print(key)' "$T/selection.json")
test "$#" -eq 72
run_flip ordinary --only "$@" --timeout 650
run_flip large --only free/dev-238 --timeout 4950
python3 "$E/check.py" "$S" "$H" "$T" "$T/checked"
cmp "$E/results.json" "$T/checked/summary.json"
python3 "$U/success.py" "$S" "$H" "$T" "$T/success"
python3 "$U/success.py" "$S" "$H" "$T" "$T/success" --audit "$T/checked" --summary "$T/success.json"
cmp "$U/results.json" "$T/success.json"
