#!/bin/bash
# From the repository root. A new directory is required. No workflow execution.
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
p=experiments/stage4/holdout
for f in inputs.py inputs.json expected.json plan.md; do
  git show "3744a3a28962dd5ed828f781154641dbed614456:$p/$f" | cmp - "$p/$f"
done
mkdir "${1:?provide a new output path}"
out=$(cd "$1" && pwd -P)
build=$(mktemp -d)
printf 'out=%s\nbuild=%s\n' "$out" "$build"
git archive 97f6de916db6f483f3e3f1b1cb5f8031667f293f Cargo.toml Cargo.lock src assets | tar xf - -C "$build"
(cd "$build" && CARGO_TARGET_DIR="$build/target" cargo build --locked --offline) >"$out/build.log" 2>&1
bin="$build/target/debug/workflow-smv"
python3 "$p/inputs.py" "$out/inputs"
python3 "$p/check.py" --legacy "$bin" "$out"
python3 "$p/diagnose.py" "$bin" "$out"
python3 "$p/local.py" "$out"
if [[ -n "${2:-}" ]]; then
  echo 'Reusing existing CodeQL artifacts. Checking analyzed file hashes.'
  cp -R "$2" "$out/codeql"
else
  mkdir "$out/codeql"
  docker run --rm --network=none --pull=never --memory=4g --cpus=2 --platform linux/arm64 \
    -v "$PWD/.tools:/opt/tools:ro" -v "$out/inputs:/inputs:ro" \
    -v "$PWD/$p/codeql.sh:/codeql.sh:ro" -v "$out/codeql:/results" \
    debian@sha256:1d04200c2ece1d4d75a2a6f8e11ebce7d86a2ae28b34bb2c9cbb3ee9f4953e75 bash /codeql.sh
fi
python3 "$p/compare.py" "$out"
python3 "$p/audit.py" "$out"
for file in models diagnosis local scans audit; do
  cmp "$out/$file.json" "$p/results/$file.json"
done
echo 'Reproduced the frozen results (including mismatches and unknowns).'
