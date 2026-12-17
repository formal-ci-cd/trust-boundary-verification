#!/bin/sh
# Run from repo root with archived data. The destination must be new.
set -eu
export PYTHONDONTWRITEBYTECODE=1
ulimit -s 65520
E=experiments/provenance/v24
B=${1:?path to workflow-smv}
S=${2:?path to v18 evidence}
I=${3:?v16 type-input}
D=${4:?new directory}
mkdir "$D"
python3 "$E/windows.py" "$B" "$S" "$D/windows"
python3 "$E/windows.py" "$B" "$S" "$D/windows" --audit
python3 "$E/paths.py" "$B" "$S" "$I" "$D/paths"
python3 "$E/paths.py" "$B" "$S" "$I" "$D/paths" --audit
python3 "$E/complete.py" "$D/paths" "$D/extra"
python3 "$E/complete.py" "$D/paths" "$D/extra" --audit
python3 "$E/latches.py" "$D/paths" "$D/extra" "$D/latches"
python3 "$E/latches.py" "$D/paths" "$D/extra" "$D/latches" --audit
python3 - "$D" "$E" <<'PY'
from pathlib import Path
import sys,json
d,e=map(Path,sys.argv[1:])
for group in ('windows','latches'):
    obs=json.loads((d/group/'summary.json').read_bytes())
    expected=json.loads((e/(group+'.json')).read_bytes())
    for ignored in ['binary','retries']:
        obs.pop(ignored,None)
        expected.pop(ignored,None)
    if obs!=expected:
        raise ValueError(group)
print("matched")
PY
