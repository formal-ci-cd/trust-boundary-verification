#!/bin/sh
set -eu
export PYTHONDONTWRITEBYTECODE=1
mkdir "${1:?specify a new directory}"
D=$(cd "$1" && pwd)
E=experiments/provenance/v19
if test "$#" -eq 2; then
    B=$2
else
    CARGO_TARGET_DIR="$D/target" cargo build --release --offline --locked
    B="$D/target/release/workflow-smv"
fi
python3 "$E/grid.py" "$D/design"
python3 "$E/source.py" "$D/two"
python3 "$E/grid.py" "$D/design" --binary "$B" --pin d6d6887833dc5a012334339dfd9f23b32a95fc1ebf5c7a74bdba62e245bc3f79 --output "$D/grid" --method backward
python3 "$E/source.py" "$D/two" --binary "$B" --pin 7312160d999744e5918857bd2ddaeccb70ab9ec9e80f70e4c4e2c9e2d1f0905e --output "$D/mixed"
cmp "$E/grid.json" "$D/grid/summary.json"
cmp "$E/mixed.json" "$D/mixed/summary.json"
