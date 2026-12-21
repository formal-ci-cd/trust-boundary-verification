#!/bin/sh
# Linux. Run from the repository root. No network access during the experiment.
set -eu
umask 077
official=$(cd "$1" && pwd)
mkdir "$2"
root=$(cd "$2" && pwd)
v="$PWD/experiments/provenance"
img=node@sha256:5ec23b7c622b00547753bc6ffd78085dd868a68aeb41c8e0a1418f033e13d96d
for family in 122 124; do
  d="$root/$family"
  mkdir "$d"
  case "$family" in
    122) generator="$v/v122/matrix.py" ;;
    124) generator="$v/v124/more.py" ;;
  esac
  python3 "$generator" "$d/plan.json"
  for run in final1 final2; do
    docker run --rm --network none --pull=never --read-only --user "$(id -u):$(id -g)" \
      --cap-drop ALL --security-opt=no-new-privileges \
      --tmpfs /tmp:rw,nosuid,nodev,size=96m --memory=1g --cpus=2 \
      -v "$d/plan.json:/data/plan.json:ro" -v "$official:/official:ro" \
      -v "$v/v122/select.cjs:/probe.cjs:ro" "$img" node /probe.cjs > "$d/$run.log" 2>&1
  done
  python3 "$v/v122/collect.py" "$d"
  cmp "$d/selection.json" "$v/v$family/selection.json"
done
