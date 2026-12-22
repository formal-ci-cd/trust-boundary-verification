#!/bin/bash
# Deliberately read only tracked material at the measured source revision.
set -euo pipefail
ulimit -s 49152
src=7d47a2dbf7ba6f763d78ff534363fdca3417ace5
d=${1:?new directory for clean rebuild}
mkdir "$d"
git archive "$src" Cargo.toml Cargo.lock src assets examples/generation-lab experiments/provenance | tar -xf - -C "$d"
cd "$d"
unset PYTHONPATH CARGO_TARGET_DIR
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1
[ ! -e outputs ] && [ ! -e target ] || exit 2
mkdir outputs
stamp() { printf '%s %s\n' "$(date '+%FT%T%z')" "$1" | tee -a outputs/steps.log; }
printf '%s\n' "$src" > outputs/source
v=experiments/provenance
b=target/release/workflow-smv
stamp build
cargo build --release --locked --offline --jobs 3
stamp demo
python3 examples/generation-lab/run.py
stamp baseline
s=outputs/sample
r=outputs/panel
python3 "$v/v163/pack.py" "$s"
python3 "$v/v163/pack.py" "$s" --audit
python3 "$v/v165/panel.py" "$s" "$r" "$b"
python3 "$v/v165/score.py" "$s" "$r" --publish
python3 "$v/v165/score.py" "$s" "$r"
python3 "$v/v165/negative.py" "$s" "$r"
python3 "$v/v165/details.py" "$s" "$r"
stamp cli
for a in '' --audit; do python3 "$v/v202/cli202.py" outputs/cli "$b" $a; done
stamp serial
for a in '' --audit; do python3 "$v/v191/measure191.py" outputs/serial "$b" 4 $a; done
python3 "$v/v191/recount.py" outputs/serial
stamp separate
for a in '' --audit; do python3 "$v/v206/compare206.py" outputs/separate "$b" $a; done
cmp "$v/v206/results.json" outputs/separate/results.json
stamp conditional
for a in '' --audit; do python3 "$v/v207/test207.py" outputs/conditional "$b" $a; done
python3 "$v/v207/score207.py" outputs/conditional --only-model
stamp parallel
for a in '' --audit; do python3 "$v/v193/runner.py" outputs/parallel "$b" --jobs 1 2 3 --workers 4 --limit 180 $a; done
cmp "$v/v193/local.json" outputs/parallel/results.json
stamp scanners
python3 "$v/v203/compare203.py"
python3 "$v/v203/audit203.py"
python3 "$v/v203/audit203.py" --test
stamp done
