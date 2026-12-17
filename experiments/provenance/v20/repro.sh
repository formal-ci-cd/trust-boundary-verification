#!/bin/sh
# Only our own generated inputs. Never run a workflow, Action or extractor on a live project.
set -eu
export PYTHONDONTWRITEBYTECODE=1
mkdir "${1:?choose a new working directory}"
D=$(cd "$1" && pwd)
V=experiments/provenance
B="$D/target/release/workflow-smv"
CARGO_TARGET_DIR="$D/target" cargo build --release --offline --locked
python3 "$V/v3/product_rebuild.py" "$B" "$D/paired"
python3 "$V/v20/prepare.py" "$D/paired" "$D/static"
python3 "$V/v18/policy.py" "$B" "$D/paired" "$D/policy" --strict
cmp "$D/policy/summary.json" "$V/v18/policy.json"
python3 "$V/v6/static_cases.py" zizmor "$D/static"
for part in 0 1;do
    docker run --rm --network=none --pull=never --memory=5g --cpus=2 --platform linux/arm64 \
        -e PART="$part" -e FINISH_BY=$(($(date +%s)+43200)) \
        -v "$PWD/.tools/codeql:/opt/tools/codeql:ro" -v "$PWD/.tools/codeql-home:/opt/tools/codeql-home:ro" \
        -v "$D/static/inputs/$part:/inputs:ro" -v "$PWD/$V/v6/codeql.sh:/codeql.sh:ro" \
        -v "$D/static/codeql:/results" debian@sha256:1d04200c2ece1d4d75a2a6f8e11ebce7d86a2ae28b34bb2c9cbb3ee9f4953e75 bash /codeql.sh
done
python3 "$V/v20/compare20.py" "$D/paired" "$D" "$D/comparison"
cmp "$D/comparison/summary.json" "$V/v20/summary.json"
