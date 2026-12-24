#!/bin/bash
# No external downloads or service actions. Invoke from the repository root.
set -euo pipefail
V=experiments/provenance
label=${1:?unused trial label}
[[ "$label" =~ ^[a-zA-Z0-9_-]+$ ]]
P="$V/v356/local-$label"
base=$(pwd -P)
[[ "$(docker context inspect --format '{{.Endpoints.docker.Host}}')" == unix://* ]]
python3 -B "$V/v356/design356.py" "$P"
python3 -B "$V/v356/design356.py" "$P" --audit
XDG_CACHE_HOME="$base/$P/cache" python3 -B "$V/v6/static_cases.py" zizmor "$P"
until_epoch=$(($(date +%s)+5400))
docker run --rm --network=none --pull=never --memory=5g --cpus=2 --platform linux/arm64 \
    -e PART=0 -e FINISH_BY="$until_epoch" \
    -v "$base/.tools/codeql:/opt/tools/codeql:ro" -v "$base/.tools/codeql-home:/opt/tools/codeql-home:ro" \
    -v "$base/$P/inputs/0:/inputs:ro" -v "$base/$V/v6/codeql.sh:/codeql.sh:ro" \
    -v "$base/$P/codeql:/results" debian@sha256:1d04200c2ece1d4d75a2a6f8e11ebce7d86a2ae28b34bb2c9cbb3ee9f4953e75 bash /codeql.sh
python3 -B "$V/v356/design356.py" "$P" --audit
