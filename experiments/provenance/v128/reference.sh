#!/bin/sh
set -eu
v=$PWD/experiments/provenance
d=$(cd "$2" && pwd)
official=$(cd "$1" && pwd)
python3 "$v/v128/extended.py" "$d/plan.json"
python3 "$v/v128/selector.py" "$d/probe.cjs"
for run in final1 final2;do
  docker run --rm --network none --pull=never --read-only --user "$(id -u):$(id -g)" \
    --cap-drop ALL --security-opt=no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,size=96m \
    --memory=1g --cpus=2 -v "$d/plan.json:/data/plan.json:ro" -v "$official:/official:ro" \
    -v "$d/probe.cjs:/probe.cjs:ro" node@sha256:5ec23b7c622b00547753bc6ffd78085dd868a68aeb41c8e0a1418f033e13d96d node /probe.cjs > "$d/$run.log" 2>&1
done
python3 "$v/v122/collect.py" "$d"
