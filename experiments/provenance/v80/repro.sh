#!/bin/sh
set -eu
export PYTHONDONTWRITEBYTECODE=1
A=experiments/provenance/v80
B=${1:?absolute binary}
D=${2:?unused destination}
mkdir "$D"
for stage in build pilot main; do
    for arg in '' --audit; do
        python3 "$A/scale.py" "$B" "$D" "$stage" --workers 16 $arg
    done
done
for arg in '' --audit; do
    python3 "$A/extend.py" "$B" "$D" longest --lower 256 --upper 256 --methods bdd deep ctl --workers 20 --timeout 10800 $arg
    python3 "$A/extend.py" "$B" "$D" longbdd --lower 160 --upper 224 --methods bdd --workers 12 --timeout 10800 $arg
    python3 "$A/extend.py" "$B" "$D" midctl --lower 64 --upper 128 --methods ctl --workers 12 --timeout 3600 $arg
done
for pos in save receive; do
    for arg in '' --audit; do
        python3 "$A/memory80.py" "$B" "$D" "$pos" $arg
    done
done
python3 "$A/report80.py" "$D" --phase longest longbdd midctl memory-save memory-receive
