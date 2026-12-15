#!/bin/sh
# Rebuild the controlled synthetic experiment without any archived workflows.
set -eu
export PYTHONDONTWRITEBYTECODE=1
cd "$(dirname "$0")/../../.."
S=experiments/provenance/v3
D=$(mktemp -d)
echo "Working directory $D"
if test "$#" -eq 0; then
  cargo build --locked --offline --target-dir "$D/target"
  binary=$D/target/debug/workflow-smv
else
  binary=$1
fi
test -x "$binary"
R=$D/paired
python3 "$S/product_rebuild.py" "$binary" "$R"
python3 "$S/product.py" "$R" "$R" "$R/product"
python3 "$S/product_audit.py" "$R" "$R" controls
python3 "$S/product_audit.py" "$R" "$R"
