#!/bin/bash
# Only committed, synthetic fixtures. A fresh build and a fresh output directory.
set -euo pipefail
d=${1:?new destination}
b=${2:?absolute path to release binary}
v=experiments/provenance
export PYTHONDONTWRITEBYTECODE=1
stamp(){ printf '%s %s\n' "$(date -u +%FT%TZ)" "$1"; }
mkdir "$d"
stamp begin
uname -sm
cargo --version
rustc --version
python3 --version
make --version | sed -n 1p
cargo build --locked --offline --release
stamp branches
python3 "$v/v181/design181.py" "$d/plan.json"
mkdir "$d/v181"
cp "$d/plan.json" "$d/v181/plan.json"
python3 "$v/v181/check181.py" "$d/v181" "$b"
python3 "$v/v181/check181.py" "$d/v181" "$b" --audit
python3 "$v/v181/paths.py" "$d/v181" "$d/paths.json"
python3 "$v/v182/branches.py" "$d/v181" "$d/v182"
python3 "$v/v182/branches.py" "$d/v181" "$d/v182" --audit
stamp external
mkdir "$d/v178" "$d/v179" "$d/v180"
python3 "$v/v178/cases178.py" "$d/v178/plan.json"
python3 "$v/v179/endings.py" "$d/v178/plan.json" "$d/v179/plan.json"
python3 "$v/v180/control.py" "$d/v179/plan.json" "$d/v180/plan.json"
for arg in '' --audit; do
    python3 "$v/v178/check178.py" "$d/v178" "$b" $arg
    python3 "$v/v179/check179.py" "$d/v178/plan.json" "$d/v179" "$b" $arg
    python3 "$v/v180/check180.py" "$d/v179" "$d/v180" "$b" $arg
done
python3 "$v/v179/eligible.py" "$d/v179"
stamp panel
python3 "$v/v163/pack.py" "$d/v163"
python3 "$v/v165/panel.py" "$d/v163" "$d/v165" "$b"
python3 "$v/v165/score.py" "$d/v163" "$d/v165" --publish
python3 "$v/v165/score.py" "$d/v163" "$d/v165"
python3 "$v/v165/details.py" "$d/v163" "$d/v165"
stamp done
