#!/bin/sh
# No downloads or executions of YAML. NuSMV runs on an authored abstract rule only.
set -eu
export PYTHONDONTWRITEBYTECODE=1
cd "$(dirname "$0")/../../.."
S=experiments/provenance/v3
W=outputs/provenance-v3
V=outputs/provenance-v2
case ${1:-public} in public|local) ;; *) echo "usage: sh check.sh [public|local]" >&2; exit 2;; esac
for t in "$S"/../test_*.py "$S"/test_*.py; do python3 "$t"; done
T=$(mktemp -d)
python3 "$S/composition.py" "$T/rule"
printf 'Rule logs: %s\n' "$T/rule"
if test "${1:-public}" = local; then
  python3 "$S/audit.py" "$V" "$W"
  python3 "$S/matched.py" audit "$W"
  python3 "$S/product_audit.py" "$V" "$W"
  python3 "$S/verify_final.py" "$W" "$W/rebuild-final"
  python3 "$S/denominators.py" "$V" "$W" outputs/provenance-study-v1/selection.json
  python3 "$S/review_record.py" check "$W/worksheets"
  for name in consistency_audit consistency_followup receipt_audit final_retries order_certificate trace_replay; do
    python3 "$S/$name.py" "$W"
  done
  python3 "$S/receipt_extension.py" audit "$W"
fi
