#!/bin/sh
set -eu
export PYTHONDONTWRITEBYTECODE=1
V=experiments/provenance
Z="$V/v35"
B=${1:?path to workflow-smv}
mkdir "${2:?new output folder}"
D=$(cd "$2" && pwd)
python3 "$Z/design35.py" "$D/task"
for mode in '' --audit;do
    python3 "$Z/measure.py" "$B" "$D/task" "$D/results" $mode
    python3 "$Z/fork.py" "$D/task" "$D/results" "$D/fork" $mode
done
cmp "$Z/models.json" "$D/results/summary.json"
cmp "$Z/rights.json" "$D/fork/totals.json"
if test "${3:-}" != --static;then exit 0;fi
R=$D
D="$R/task"
python3 "$V/v6/static_cases.py" zizmor "$D/static"
for part in 0 1;do
    docker run --rm --network=none --pull=never --memory=5g --cpus=2 --platform linux/arm64 \
        -e PART="$part" -e FINISH_BY=$(($(date +%s)+43200)) \
        -v "$PWD/.tools/codeql:/opt/tools/codeql:ro" -v "$PWD/.tools/codeql-home:/opt/tools/codeql-home:ro" \
        -v "$D/static/inputs/$part:/inputs:ro" -v "$PWD/$V/v6/codeql.sh:/codeql.sh:ro" \
        -v "$D/static/codeql:/results" debian@sha256:1d04200c2ece1d4d75a2a6f8e11ebce7d86a2ae28b34bb2c9cbb3ee9f4953e75 bash /codeql.sh
done
python3 "$Z/measure.py" "$B" "$D" "$R/results" --audit --compare "$R/comparison"
cmp "$Z/comparison.json" "$R/comparison/total.json"
cmp "$Z/pairs.json" "$R/comparison/pairs.json"
