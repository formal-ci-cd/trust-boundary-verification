#!/bin/sh
set -eu
export PYTHONDONTWRITEBYTECODE=1
mkdir "${1:?new output directory required}"
D=$(cd "$1" && pwd)
E=experiments/provenance/v21
if test "$#" -eq 2; then
    B="$2"
else
    CARGO_TARGET_DIR="$D/target" cargo build --release --locked --offline
    B="$D/target/release/workflow-smv"
fi
PIN=185a1f767ebcb188088cb68a79501c196e9a66081d624a033a5136b874e8a475
python3 "$E/pairs.py" "$D/design"
python3 "$E/pairs.py" "$D/design" --pin "$PIN" --binary "$B" --out "$D/fork"
python3 "$E/pairs.py" "$D/design" --pin "$PIN" --binary "$B" --out "$D/tie" --tie
python3 "$E/audit.py" "$D" "$D/audited"
cmp "$D/fork/summary.json" "$E/fork.json"
cmp "$D/tie/summary.json" "$E/tie.json"
cmp "$D/audited/audit.json" "$E/audit.json"
