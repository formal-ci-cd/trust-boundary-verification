#!/bin/sh
# Synthetic workflows only. Binary, new destination; optional --static needs the local v20 environment.
set -eu
export PYTHONDONTWRITEBYTECODE=1
V=experiments/provenance
A="$V/v30"
B=${1:?workflow-smv}
mkdir "${2:?new output path}"
D=$(cd "$2" && pwd)
python3 "$A/design.py" "$D/plan"
python3 "$A/check.py" "$B" "$D/plan" "$D/trials"
python3 "$A/check.py" "$B" "$D/plan" "$D/trials" --audit
if test "${3:-}" != --static;then
    python3 "$A/report.py" "$D" "$D/report" --model-only
    exit 0
fi
python3 "$A/static_input.py" "$D/plan" "$D/static"
python3 "$V/v6/static_cases.py" zizmor "$D/static"
for part in 0 1;do
    docker run --rm --network=none --pull=never --memory=5g --cpus=2 --platform linux/arm64 \
        -e PART="$part" -e FINISH_BY=$(($(date +%s)+43200)) \
        -v "$PWD/.tools/codeql:/opt/tools/codeql:ro" -v "$PWD/.tools/codeql-home:/opt/tools/codeql-home:ro" \
        -v "$D/static/inputs/$part:/inputs:ro" -v "$PWD/$V/v6/codeql.sh:/codeql.sh:ro" \
        -v "$D/static/codeql:/results" debian@sha256:1d04200c2ece1d4d75a2a6f8e11ebce7d86a2ae28b34bb2c9cbb3ee9f4953e75 bash /codeql.sh
done
python3 "$A/report.py" "$D" "$D/report"
cmp "$A/results.json" "$D/report/summary.json"
