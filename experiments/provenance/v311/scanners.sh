#!/bin/bash
# Run at the repository root. Only inert registered YAML files enter the scanners.
set -euo pipefail
V=experiments/provenance
P=$V/v311/local-${1:?new trial label}
[[ $1 =~ ^[a-zA-Z0-9_-]+$ ]]
python3 -B "$V/v311/panel311.py" "$P"
python3 -B "$V/v311/panel311.py" "$P" --audit
python3 -B "$V/v6/static_cases.py" zizmor "$P"
until_epoch=$(($(date +%s)+7200))
docker run --rm --network=none --pull=never --memory=5g --cpus=2 --platform linux/arm64 \
    -e PART=0 -e FINISH_BY="$until_epoch" \
    -v "$PWD/.tools/codeql:/opt/tools/codeql:ro" -v "$PWD/.tools/codeql-home:/opt/tools/codeql-home:ro" \
    -v "$PWD/$P/inputs/0:/inputs:ro" -v "$PWD/$V/v6/codeql.sh:/codeql.sh:ro" \
    -v "$PWD/$P/codeql:/results" debian@sha256:1d04200c2ece1d4d75a2a6f8e11ebce7d86a2ae28b34bb2c9cbb3ee9f4953e75 bash /codeql.sh
python3 -B "$V/v311/compare311.py" "$P"
