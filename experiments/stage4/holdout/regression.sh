#!/bin/bash
# From the repository root. Rebuild both compilers without changing the checkout.
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
p=experiments/stage4/holdout
before=9b64195de3d81db48cc163979415f91c0e6628dd
after=56e05e17a29c2954868b0cf216b84697f0fa751c
for f in inputs.py inputs.json expected.json plan.md; do
  git show "3744a3a28962dd5ed828f781154641dbed614456:$p/$f" | cmp - "$p/$f"
done
mkdir "${1:?provide a new output path}"
out=$(cd "$1" && pwd -P)
echo "out=$out"
for rev in "$before" "$after"; do
  build="$out/$rev"
  mkdir "$build"
  git archive "$rev" Cargo.toml Cargo.lock src assets | tar xf - -C "$build"
  (cd "$build" && CARGO_TARGET_DIR="$build/target" cargo build --offline --locked) >"$build/build.log" 2>&1
done
git archive "$after" "$p" experiments/stage4/run.py experiments/stage4/historical | tar xf - -C "$out/$after"
python3 "$out/$after/$p/regression.py" "$out/$before/target/debug/workflow-smv" \
  "$out/$after/target/debug/workflow-smv" "$out/check"
cmp "$out/check/regression.json" "$p/regression.json"
echo 'regression.json matches'
