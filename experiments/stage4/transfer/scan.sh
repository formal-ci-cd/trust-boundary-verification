#!/bin/bash
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
p=experiments/stage4/transfer
h=experiments/stage4/holdout
mkdir "${1:?provide new output path}"
out=$(cd "$1" && pwd -P)
python3 "$p/fixtures.py" "$out/inputs"
if [[ -n "${2:-}" ]]; then
  cp -R "$2" "$out/codeql"
else
  mkdir "$out/codeql"
  docker run --rm --network=none --pull=never --memory=4g --cpus=2 --platform linux/arm64 \
    -v "$PWD/.tools:/opt/tools:ro" -v "$out/inputs:/inputs:ro" \
    -v "$PWD/$h/codeql.sh:/codeql.sh:ro" -v "$out/codeql:/results" \
    debian@sha256:1d04200c2ece1d4d75a2a6f8e11ebce7d86a2ae28b34bb2c9cbb3ee9f4953e75 bash /codeql.sh
fi
python3 "$p/scan.py" "$out"
cmp "$p/results/scans.json" "$out/scans.json"
