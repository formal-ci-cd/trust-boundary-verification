#!/bin/sh
# From the project root. Requires the frozen, local-only archives listed in README.
set -eu
export PYTHONDONTWRITEBYTECODE=1
ulimit -s 49152
V=experiments/provenance
A=$V/v153
D=${1:?choose a NEW directory directly under outputs}
test "$(dirname "$D")" = outputs
mkdir "$D"
cargo build --offline --release --locked
B=$PWD/target/release/workflow-smv
S=outputs/provenance-v71/dataset
python3 "$V/v71/verify.py" --dataset "$S"
for audit in '' --audit; do
    python3 "$A/roots153.py" "$B" "$S" outputs/provenance-v76/inputs.csv "$D/repeat" $audit
    python3 "$V/v29/panel.py" "$B" outputs "$D/panel" $audit
done
python3 "$A/cohort.py" "$S/roots.json" outputs/provenance-study-v1/archive "$D/bundles"
python3 "$A/pairs.py" "$B" outputs "$D"
for name in controls guards; do
    flag=''
    if [ "$name" = guards ]; then flag=--guards; fi
    P=$D/$name
    python3 "$A/controls.py" "$P" $flag
    python3 "$A/verify153.py" "$B" "$P" $flag
    python3 "$A/verify153.py" "$B" "$P" $flag --audit
    python3 "$V/v6/static_cases.py" zizmor "$P"
    docker run --rm --network=none --pull=never --memory=5g --cpus=2 --platform linux/arm64 \
        -e PART=0 -e FINISH_BY=$(($(date +%s)+3600)) \
        -v "$PWD/.tools/codeql:/opt/tools/codeql:ro" -v "$PWD/.tools/codeql-home:/opt/tools/codeql-home:ro" \
        -v "$PWD/$P/inputs/0:/inputs:ro" -v "$PWD/$V/v6/codeql.sh:/codeql.sh:ro" \
        -v "$PWD/$P/codeql:/results" debian@sha256:1d04200c2ece1d4d75a2a6f8e11ebce7d86a2ae28b34bb2c9cbb3ee9f4953e75 bash /codeql.sh
done
python3 "$A/score.py" "$D" "$D/recount.json"
cmp "$D/recount.json" "$A/results.json"
