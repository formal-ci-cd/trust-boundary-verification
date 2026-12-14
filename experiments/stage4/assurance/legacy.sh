#!/bin/bash
# Use the archived October capture without changing it. Work in a new folder.
set -euo pipefail
umask 077
export PYTHONDONTWRITEBYTECODE=1
w=$1
old=outputs/paper-replay-64da59f
mkdir "$w"
mkdir -p "$w"/{tan,old/.github}
cp "$2" "$w/current"
cp -R "$old/captured" "$w/"
cp -R "$old/old/.github/workflows" "$w/old/.github/"
python3 experiments/stage4/composite/fixtures.py "$w/tan/inputs"
python3 experiments/stage4/october/current.py "$w" >"$w/current.log" 2>&1 &
small=$!
python3 experiments/stage4/composite/model.py "$w/current" "$w/tan" >"$w/tan.log" 2>&1 &
cache=$!
wait "$small"
wait "$cache"
python3 experiments/stage4/october/context.py "$w" >"$w/context.log" 2>&1
python3 experiments/stage4/assurance/legacy.py "$w"
