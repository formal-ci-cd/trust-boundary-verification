#!/bin/sh
set -eu
v=$PWD/experiments/provenance/v136
d=$(cd "$2" && pwd)
ref=$(cd "$1" && pwd)
python3 "$v/archives.py" "$d"
for test in 1 2;do
  docker run --rm --network none --pull=never --read-only --user "$(id -u):$(id -g)" \
    --cap-drop ALL --security-opt=no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,size=96m \
    --memory=1g --cpus=2 -v "$d:/data:ro" -v "$ref:/reference:ro" \
    -v "$v/extract.cjs:/check.cjs:ro" node@sha256:5ec23b7c622b00547753bc6ffd78085dd868a68aeb41c8e0a1418f033e13d96d node /check.cjs > "$d/results$test.json"
  python3 -c 'import json,sys; assert len(json.load(open(sys.argv[1])))==12' "$d/results$test.json"
done
cmp "$d/results1.json" "$d/results2.json"
sha256sum "$d/results1.json"
