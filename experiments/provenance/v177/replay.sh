#!/bin/bash
# Run from the repository root. Only precommitted, inert teaching fixtures.
set -euo pipefail
ulimit -s 49152
commit=eb05971d7151f9f4081a3402755e5e7794b8ab22
dest=${1:?new directory for isolated replay}
mkdir "$dest"
stamp() { printf '%s %s\n' "$(date '+%FT%T%z')" "$1"; }
git archive "$commit" Cargo.lock Cargo.toml src assets experiments/provenance/v{156,157,161,162,163,165,166,169,171,172,173,176} | tar -xf - -C "$dest"
cd "$dest"
unset PYTHONPATH CARGO_TARGET_DIR
export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
v=experiments/provenance
b=target/release/workflow-smv
test ! -e target
test ! -e outputs
mkdir outputs
stamp build
cargo build --offline --locked --release
stamp demo
python3 "$v/v176/demo.py" outputs/demo
stamp cases
s=outputs/sample
d=outputs/panel
python3 "$v/v163/pack.py" "$s"
python3 "$v/v163/pack.py" "$s" --audit
stamp panel
python3 "$v/v165/panel.py" "$s" "$d" "$b"
python3 "$v/v165/score.py" "$s" "$d" --publish
python3 "$v/v165/score.py" "$s" "$d"
python3 "$v/v165/negative.py" "$s" "$d"
python3 "$v/v165/details.py" "$s" "$d"
stamp conditions
d=outputs/controls
python3 "$v/v166/scenarios.py" "$d"
python3 "$v/v166/ancestors.py" "$d/chain"
for option in '' --audit; do
    python3 "$v/v166/trial.py" "$d" "$d/first" "$b" $option
    python3 "$v/v166/trial.py" "$d/chain" "$d/second" "$b" --chain $option
done
stamp generations
d=outputs/generations
mkdir "$d"
python3 "$v/v169/design169.py" "$d/labels.json"
python3 "$v/v169/check169.py" "$d/labels.json" "$d/first" "$b"
python3 "$v/v169/check169.py" "$d/labels.json" "$d/first" "$b" --audit
python3 "$v/v169/negative.py" "$d/first"
stamp assumptions
d=outputs/provenance-v171
mkdir "$d"
python3 "$v/v171/design.py" "$d/plan.json"
python3 "$v/v171/test171.py" "$d" "$b"
python3 "$v/v171/test171.py" "$d" "$b" --audit
d=outputs/provenance-v172
mkdir "$d"
python3 "$v/v172/branch.py" "$d/plan.json"
python3 "$v/v172/assess.py" "$d" "$b"
python3 "$v/v172/assess.py" "$d" "$b" --audit
stamp histories
python3 "$v/v173/history.py" outputs outputs/combined
python3 "$v/v173/history.py" outputs outputs/combined --audit
stamp done
