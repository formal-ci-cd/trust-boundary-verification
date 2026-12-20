#!/bin/sh
set -eu
export PYTHONDONTWRITEBYTECODE=1
B=${1:?absolute binary}
D=${2:?unused destination}
A=experiments/provenance/v79
mkdir "$D"
python3 "$A/design.py" "$D/matched.json"
PYTHONPATH="$A" python3 - "$D" <<'PY'
from design import *
p=generate()
for r in p.values():
    r["files"]={name:sha(v) for name,v in fixture(r["options"],True).items()}
with (Path(sys.argv[1])/"plan.json").open("xb") as f:f.write(canonical(p))
PY
for phase in '' --audit; do
    python3 "$A/experiment.py" "$B" "$D/matched.json" "$D/pilot" --small --workers 14 $phase
done
for phase in '' --audit; do
    python3 "$A/experiment.py" "$B" "$D/matched.json" "$D/base" --workers 14 $phase
done
for kind in sat bdd ctl; do
    for phase in '' --audit; do
        python3 "$A/cli.py" "$B" "$D" "$kind" --workers 14 $phase
    done
done
for phase in '' --audit; do
    python3 "$A/summary.py" "$D" "$B" $phase
done
