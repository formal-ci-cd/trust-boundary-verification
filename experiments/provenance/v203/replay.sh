#!/bin/bash
set -euo pipefail
P=${1:?new output below outputs/}
until_epoch=${2:?stop starting new pairs at this epoch}
[[ $P =~ ^outputs/[a-zA-Z0-9_-]+(/[a-zA-Z0-9_-]+)?$ ]]
[[ $until_epoch =~ ^[0-9]+$ ]]
V=experiments/provenance
case "${3:-all}" in
  all)
    python3 -B "$V/v203/prepare203.py" "$P"
    python3 -B "$V/v6/static_cases.py" zizmor "$P" ;;
  codeql) ;;
  *) exit 2 ;;
esac
python3 -B "$V/v203/prepare203.py" "$P" --audit
echo "1f4f85cf8c5a8b0f32bc18653f978dfdd319732c063f64c8b051cc92fb95f651  $P/plan.json" | shasum -a 256 -c -
docker run --rm --network=none --pull=never --memory=5g --cpus=2 --platform linux/arm64 \
    -e PART=0 -e FINISH_BY="$until_epoch" \
    -v "$PWD/.tools/codeql:/opt/tools/codeql:ro" -v "$PWD/.tools/codeql-home:/opt/tools/codeql-home:ro" \
    -v "$PWD/$P/inputs/0:/inputs:ro" -v "$PWD/$V/v6/codeql.sh:/codeql.sh:ro" \
    -v "$PWD/$P/codeql:/results" debian@sha256:1d04200c2ece1d4d75a2a6f8e11ebce7d86a2ae28b34bb2c9cbb3ee9f4953e75 bash /codeql.sh
