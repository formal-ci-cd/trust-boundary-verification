#!/bin/sh
# Repository root. This does not run any GitHub Actions.
set -eu
umask 077
bin=${1:?workflow-smv binary required}
out=${2:?new directory required}
mkdir "$out"
v=experiments/provenance
python3 -B "$v/v531/check531.py" "$out/531" "$bin"
python3 -B "$v/v535/dispatch535.py" "$out/535" "$bin"
python3 -B "$v/v537/composite537.py" "$out/537" "$bin"
python3 -B "$v/v531/verify531.py" --compare "$out"
python3 -B "$v/v531/alternatives531.py" "$out/531" "$out/alternatives" "$bin"
cmp "$out/alternatives/results.json" "$v/v531/alternatives.json"
