#!/bin/bash
set -euo pipefail
P=${1:?new output folder relative to repository}
V=experiments/provenance
python3 -B "$V/v168/prepare.py" "${2:-outputs/provenance-v166}" "$P"
python3 -B "$V/v6/static_cases.py" zizmor "$P"
docker run --rm --network=none --pull=never --memory=5g --cpus=2 --platform linux/arm64 \
    -e PART=0 -e FINISH_BY=$(($(date +%s)+3600)) \
    -v "$PWD/.tools/codeql:/opt/tools/codeql:ro" -v "$PWD/.tools/codeql-home:/opt/tools/codeql-home:ro" \
    -v "$PWD/$P/inputs/0:/inputs:ro" -v "$PWD/$V/v6/codeql.sh:/codeql.sh:ro" \
    -v "$PWD/$P/codeql:/results" debian@sha256:1d04200c2ece1d4d75a2a6f8e11ebce7d86a2ae28b34bb2c9cbb3ee9f4953e75 bash /codeql.sh
