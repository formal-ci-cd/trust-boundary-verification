#!/bin/bash
# Run from repo root. Requires Python 3.11+, NuSMV 2.7.0, the archived local packet and Rust bundle.
set -euo pipefail
umask 077
export PYTHONDONTWRITEBYTECODE=1
old=8ecb091f540065057e2c4045e21678494eba19b5
o=experiments/stage4/october
c=experiments/stage4/composite
mkdir "$1"
b=$(cd "$1" && pwd -P)
mkdir "$b/old" "$b/legacy-static" "$b/tan"
git archive "$old" tools tests .github/workflows results/paper-evidence experiments/github-actions \
  requirements-analysis.txt experiments/public-cases/tanstack results/core-artifact-subset/analysis.json \
  results/tanstack-cache-chain/common-path-pre/analysis.json results/tanstack-cache-chain/common-path-mitigation/analysis.json \
  results/core-artifact-tool-baselines/property-level-comparison.json results/tanstack-cache-chain/property-level-comparison.json |
  tar -x -C "$b/old"
git archive "$old" results/core-artifact-tool-baselines results/tanstack-cache-chain \
  results/additional-sisakulint-baseline results/additional-poutine-baseline | tar -x -C "$b/legacy-static"
uv venv --offline --no-project --python 3.13 "$b/venv"
uv pip install --offline --python "$b/venv/bin/python" -r "$b/old/requirements-analysis.txt"
(
  cd "$b/old"
  ../venv/bin/python tools/build_paper_evidence.py --output ../reproduced
  cmp results/paper-evidence/evidence-index.json ../reproduced/evidence-index.json
  mkdir ../published
  ../venv/bin/python tools/evaluate_artifact_subset.py . --nusmv "$(command -v NuSMV)" --output ../published/artifact
  for v in pre-incident mitigation; do
    ../venv/bin/python tools/evaluate_cache_subset.py "experiments/public-cases/tanstack/$v" \
      --composites experiments/public-cases/tanstack/composite-contracts.json --policy historical-pre-2026-06-26 \
      --nusmv "$(command -v NuSMV)" --output "../published/$v"
  done
)
(
  cd "$b/legacy-static"
  for k in zizmor sisakulint poutine codeql-default codeql-broad; do
    gzip -dc "results/core-artifact-tool-baselines/$k.json.gz" > "$k.json"
  done
  ../venv/bin/python ../old/tools/summarize_core_tool_baselines.py --zizmor zizmor.json \
    --sisakulint sisakulint.json --poutine poutine.json --codeql-default codeql-default.json \
    --codeql-broad codeql-broad.json --root ../old --output artifacts
  ../venv/bin/python ../old/tools/compare_tanstack_outputs.py --root . --output tanstack.json
  cmp tanstack.json results/tanstack-cache-chain/property-level-comparison.json
  cmp artifacts/property-level-comparison.json results/core-artifact-tool-baselines/property-level-comparison.json
)
"$b/venv/bin/python" "$o/capture.py" "$b"
"$b/venv/bin/python" "$o/cross.py" "$b" outputs/registry-eval-f8bd432/packet outputs/xeon-final-20261214-502b521/wide/long
git diff --exit-code 64da59f -- Cargo.toml Cargo.lock src assets
cargo build --locked --offline
cp target/debug/workflow-smv "$b/current"
python3 "$o/current.py" "$b" > "$b/current.log"
python3 "$c/fixtures.py" "$b/tan/inputs"
python3 "$c/model.py" "$b/current" "$b/tan" > "$b/tan.log"
python3 "$o/context.py" "$b"
python3 "$o/tables.py" "$b" "$b/tables"
for name in matrix artifact tanstack cross; do
  cmp "$o/tables/$name.csv" "$b/tables/$name.csv"
done
