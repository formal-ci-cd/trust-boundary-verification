#!/bin/sh
# Run from the repository root. This script never executes a workflow.
set -eu
export PYTHONDONTWRITEBYTECODE=1
E=experiments/provenance/v16
case ${2:-small} in small|full) ;; *) echo 'mode: small or full' >&2;exit 2;; esac
mkdir "${1:?specify a new output directory and optionally full}"
R=$(cd "$1" && pwd)
B="$R/target/release/workflow-smv"
CARGO_TARGET_DIR="$R/target" cargo build --release --offline --locked
python3 "$E/test_controls.py"
python3 "$E/finite.py" "$R/reference"
python3 "$E/finite.py" "$R/reference" --pin d85a0b836fc22d6121600b6b7630c398be9acc2dd63ad6ad59f98af8f1101f04 --binary "$B" --output "$R/mini"
python3 "$E/filters.py" "$B" "$R/filters"
python3 "$E/example.py" "$R" "$R/example.json"
if [ "${2:-small}" = small ]; then exit 0; fi

# Local historical samples must be present. The rank lists are checked in scan.py.
ulimit -s 65520
mkdir "$R/base"
git archive -o "$R/previous.tar" c426408c2ce5ab295b4b5b372772e122810a5acb Cargo.toml Cargo.lock src assets
tar -xf "$R/previous.tar" -C "$R/base"
CARGO_TARGET_DIR="$R/base/target" cargo build --manifest-path "$R/base/Cargo.toml" --release --locked --offline
python3 "$E/scan.py" "$R/base/target/release/workflow-smv" "$R/orig" original --flatten
python3 "$E/scan.py" "$B" "$R/off" original
python3 "$E/scan.py" "$B" "$R/watch" trace-upload-presence --flatten
python3 "$E/scan.py" "$B" "$R/strict" assume-upload-present --flatten
python3 "$E/paired.py" "$R" "$R/paired.json"
python3 "$E/scan.py" "$B" "$R/input" assume-upload-input --flatten
# Repeat the projections as in the study. Old/new modes here all use the final compiler.
python3 "$E/scan.py" "$B" "$R/off2" original
python3 "$E/scan.py" "$B" "$R/watch2" trace-upload-presence
python3 "$E/scan.py" "$B" "$R/strict2" assume-upload-present
python3 "$E/input_projection.py" "$R" "$R/input-projection.json"
for mode in watch strict; do
    python3 "$E/checker16.py" "$R/$mode" "$R/$mode-sat" --workers 4 --timeout 20
    python3 "$E/checker16.py" "$R/$mode" "$R/$mode-retry" --workers 3 --retry "$R/$mode-sat" --timeout 90 --bound 64
done

python3 "$E/layout.py" "$B" "$R" "$R/direct-layout" --workers 4 --timeout 30
python3 "$E/invariants.py" "$B" "$R" "$R/direct-layout/design.json" "$R/equiv"
python3 "$E/invariants.py" "$B" "$R" "$R/direct-layout/design.json" "$R/negative" --mutate
python3 "$E/recheck.py" "$R/equiv" "$R/replay" --workers 3
python3 "$E/additional_induction.py" "$R/equiv" "$R/replay" "$R/inductive"
python3 "$E/backward.py" "$R/inductive" "$R/backward"

python3 "$E/recheck.py" "$R" "$R/members" --kind member --reduced --workers 2 --timeout 180 --schedules 1
python3 "$E/remainder.py" "$R" "$R/proof-member" member dev-352
python3 "$E/recheck.py" "$R" "$R/objects" --kind object --reduced --workers 3 --timeout 120 --schedules 1
python3 "$E/recheck.py" "$R" "$R/direct" --kind object --direct --timeout 120 --only dev-231 confirm-131 dev-285
python3 "$E/recheck.py" "$R" "$R/more-objects" --kind object --reduced --timeout 900 --schedules 1 --only dev-238
python3 "$E/replay_long.py" "$R/more-objects" "$R/long-replay"
python3 "$E/remainder.py" "$R" "$R/back-object" object dev-285 dev-252 confirm-095 dev-294 confirm-173 --method backward --timeout 100
python3 "$E/remainder.py" "$R" "$R/proof-object" object dev-294 confirm-173
python3 "$E/barrier.py" "$R" "$R/join"
python3 "$E/relax.py" "$R" "$R/released"
python3 "$E/recheck.py" "$R" "$R/input-control" --kind object --input-mode --reduced --timeout 200 --schedules 1 --only dev-352
python3 "$E/save_witness.py" "$R" "$R/complement" --workers 3
python3 "$E/short_save.py" "$R" "$R/short"
python3 "$E/ordered_save.py" "$R" "$R/order-last"
python3 "$E/layout_input.py" "$B" "$R" "$R/type-input"
python3 "$E/downstream.py" "$B" "$R" "$R/schema"
python3 "$E/impact.py" "$B" "$R/impact"
for mode in strict watch; do
    python3 "$E/checker16.py" "$R/$mode" "$R/$mode-bdd" --method backward --timeout 150 --workers 1 --only dev-080 dev-153
    python3 "$E/checker16.py" "$R/$mode" "$R/$mode-bdd2" --method backward --timeout 90 --workers 1 --only confirm-406 dev-343
done
python3 "$E/summary.py" "$R" "$R" "$R/summary.json"
