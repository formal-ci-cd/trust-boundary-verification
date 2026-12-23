#!/bin/bash
# Rebuild from a Git snapshot, without local outputs, network or CI execution.
set -euo pipefail
ulimit -s 49152
rev=d9d7911f07f518dc2f2b6d919fe33cb2946c3b61
d=${1:?path to a new replay directory}
mkdir "$d"
git archive "$rev" Cargo.toml Cargo.lock src assets tests .github/workflows benchmarks/{corpus,corpus-sat,corpus-setup-restore} experiments/provenance examples/{generation-lab,receipt-control} | tar xf - -C "$d"
cd "$d"
unset PYTHONPATH CARGO_TARGET_DIR
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1
[ ! -e outputs ] && [ ! -e target ] || exit 2
mkdir outputs
printf '%s\n' "$rev" >outputs/revision
v=experiments/provenance
b=target/release/workflow-smv
stamp() { printf '%s %s\n' "$(date '+%FT%T%z')" "$1" | tee -a outputs/steps.log; }
stamp rust
cargo fmt --all --check
cargo clippy --locked --offline --workspace --all-targets -- -D warnings
cargo test --workspace --locked --offline | tee outputs/tests.log
cargo build --offline --locked --release
stamp examples
python3 examples/generation-lab/run.py
python3 examples/receipt-control/run.py
stamp auxiliary
for a in '' --audit; do python3 "$v/v211/test211.py" outputs/aux "$b" $a; done
python3 "$v/v211/contrast.py" outputs/aux
python3 "$v/v211/bound.py"
python3 "$v/v211/prefix211.py" outputs/aux
python3 "$v/v211/scan211.py"
stamp terminal
for a in '' --audit; do python3 "$v/v208/check208.py" outputs/terminal "$b" $a; done
python3 "$v/v208/recount.py" outputs/terminal
stamp traces
for a in '' --audit; do python3 "$v/v210/paths210.py" outputs/terminal outputs/traces $a; done
python3 "$v/v210/validate.py" outputs/terminal outputs/traces
stamp induction
for a in '' --audit; do
    python3 "$v/v214/proof214.py" outputs/grid "$b" $(($(date +%s)+1000)) $a
    python3 "$v/v215/late.py" outputs/grid outputs/late $a
    python3 "$v/v215/connect.py" outputs/grid outputs/loops $a
done
python3 "$v/v215/combine.py" --replay outputs/grid outputs/late outputs/loops
stamp recount
for item in v185/recount v190/recount v191/recount v193/characterize v198/repeat v199/compare v200/compare v201/reconcile v203/compare203 v203/audit203 v205/recount v207/score207 v207/audit207 v213/recount v215/combine v217/results; do
    python3 "$v/$item.py"
done
python3 "$v/v203/audit203.py" --test
stamp complete
