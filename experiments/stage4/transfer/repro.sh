#!/bin/bash
# Repository root, new output directory, local synthetic inputs only.
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
p=experiments/stage4/transfer
target=ef48c48750e494eb36bb6ddc448f097e954b8076
lock=55a3dba64459d80a3f985e840382bf7cff08c6fa
for f in fixtures.py plan.md inputs.json expected.json; do
  git show "$lock:$p/$f" | cmp - "$p/$f"
done
for f in experiments/stage4/{run,historical/{probes,standard}}.py; do
  git show "$target:$f" | cmp - "$f"
done
mkdir "${1:?provide a new output path}"
out=$(cd "$1" && pwd -P)
build=$(mktemp -d)
printf 'out=%s\nbuild=%s\n' "$out" "$build"
git archive "$target" Cargo.toml Cargo.lock src assets | tar xf - -C "$build"
(cd "$build" && CARGO_TARGET_DIR="$build/target" cargo build --locked --offline) >"$out/build.log" 2>&1
python3 "$p/fixtures.py" "$out/inputs"
python3 "$p/measure.py" "$build/target/debug/workflow-smv" "$out"
python3 "$p/local.py" "$out"
python3 "$p/audit.py" "$out"
for f in models.json local.json audit.json; do
  cmp "$out/$f" "$p/results/$f"
done
echo 'All three result files match.'
