#!/bin/bash
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
p=experiments/stage4/transfer
for f in fixtures.py inputs.json expected.json; do
  git show "55a3dba64459d80a3f985e840382bf7cff08c6fa:$p/$f" | cmp - "$p/$f"
done
git show "85ce44e0098143336f554eaf7ca2415da956b3bb:$p/invariant-plan.md" | cmp - "$p/invariant-plan.md"
build=$(mktemp -d)
echo "build=$build"
git archive 2ccda78782acca6adf8856073ab4bde73454c742 Cargo.toml Cargo.lock src assets | tar xf - -C "$build"
(cd "$build" && CARGO_TARGET_DIR="$build/target" cargo build --locked --offline) >"$build/build.log" 2>&1
python3 "$p/invariants.py" "$build/target/debug/workflow-smv" "${1:?provide new output path}"
cmp "$p/results/invariants.json" "$1/invariants.json"
echo 'Reproduced all prefix checks.'
