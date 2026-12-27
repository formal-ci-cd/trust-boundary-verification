#!/bin/sh
# Offline synthetic inputs only. No GitHub access.
set -eu
umask 077
b=${1:?workflow-smv required}
root=${2:?unused directory required}
mkdir "$root"
v=experiments/provenance/v539
python3 -B "$v/design539.py"
python3 -B "$v/measure539.py" "$root/normal" "$b"
python3 -B "$v/measure539.py" "$root/measured" "$b" --rss
cmp "$root/normal/measure.json" "$root/measured/measure.json"
python3 -B "$v/witness539.py" "$b" "$root/normal" "$root/witness"
python3 -B - "$v" "$root" <<'PY'
import sys,json
from pathlib import Path
v,root=map(Path,sys.argv[1:])
a,b=[json.loads(p.read_bytes()) for p in (v/'measure.json',root/'normal/measure.json')]
for field in ('compiler','solver'):
    if a.pop(field)!=b.pop(field):
        print("different executable",field)
if a!=b: raise SystemExit("generated data differ")
PY
python3 -B "$v/score539.py"
python3 -B "$v/matched539.py"
