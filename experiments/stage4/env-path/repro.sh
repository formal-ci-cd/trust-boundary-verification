#!/bin/bash
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
p=experiments/stage4/env-path
before=761ceb8a567b656352c6ea4dd200e7cfea6af8c0
after=2ccda78782acca6adf8856073ab4bde73454c742
for f in plan.md cases.py inputs.json; do
  git show "f00eeb8ddb4180b404562f56a34a9eb7a348753f:$p/$f" | cmp - "$p/$f"
done
mkdir "${1:?provide new output path}"
out=$(cd "$1" && pwd -P)
echo "out=$out"
python3 "$p/cases.py" "$out/inputs"
for rev in "$before" "$after"; do
  build=$(mktemp -d)
  echo "$rev build=$build"
  git archive "$rev" Cargo.toml Cargo.lock src assets | tar xf - -C "$build"
  (cd "$build" && CARGO_TARGET_DIR="$build/target" cargo build --locked --offline) >"$out/$rev.log" 2>&1
  if [[ "$rev" == "$before" ]]; then old="$build/target/debug/workflow-smv"; fi
done
python3 "$p/check.py" "$old" "$build/target/debug/workflow-smv" "$out"
cmp "$p/results.json" "$out/results.json"
echo 'Both compilers reproduced the saved results.'
