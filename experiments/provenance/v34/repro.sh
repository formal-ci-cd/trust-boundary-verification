#!/bin/sh
set -eu
export PYTHONDONTWRITEBYTECODE=1
V=experiments/provenance
M="$V/v34"
B=${1:?workflow-smv executable}
mkdir "${2:?new output folder}"
N=$(cd "$2" && pwd)
python3 "$V/v19/grid.py" "$N/source"
python3 "$V/v19/scale.py" "$B" "$N/source" "$N/scale"
for t in first repeat2 repeat3 repeat4;do
    case "$t" in
        repeat2|repeat4) flag=--reverse ;;
        *) flag= ;;
    esac
    python3 "$M/constant.py" "$N/scale" "$N/$t" $flag
    python3 "$M/constant.py" "$N/scale" "$N/$t" $flag --audit
done
python3 "$M/report.py" "$N" "$N/results.json"
