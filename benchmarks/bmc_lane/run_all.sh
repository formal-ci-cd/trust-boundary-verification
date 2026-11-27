#!/usr/bin/env bash
# BMC レーン再実行 @HEAD(2119832 由来、working tree b34bee4: src 同一)。
# 手順は旧 unity-bmc/mut-bmc-head と同法: compile → CTLSPEC 除去 + INVARSPEC 7 性質 →
# NuSMV -source (go_bmc + check_invar_bmc_inc -a zigzag -k 40)、1 構成 timeout 600s。
set -uo pipefail
cd /repo
OUT=/repo/outputs/rust/ours-bmc-2119832
BIN=/tmp/target/debug/workflow-smv
mkdir -p "$OUT"

echo "== cargo build --locked"
cargo build --locked 2>&1 | tail -3 || { echo BUILD-FAILED; exit 1; }
$BIN --version 2>/dev/null || true
sha256sum "$BIN" | head -c 96; echo

PROPS="transfer untrusted_saved untrusted_transfer privileged_untrusted_download untrusted_use privileged_untrusted_use possible_privileged_untrusted_use"

run_one() {
  id=$1; dir=$2
  local t0=$SECONDS
  local ymls; ymls=$(ls "$dir"/.github/workflows/*.yml | sort)
  $BIN compile $ymls --output "$OUT/$id.smv" > "$OUT/$id.compile.log" 2>&1
  local crc=$?
  echo "COMPILE $id rc=$crc"
  [ $crc -ne 0 ] && return 0
  python3 - "$OUT/$id.smv" "$OUT/$id.probe.smv" <<'PYEOF'
import sys
src, dst = sys.argv[1], sys.argv[2]
props = ["transfer","untrusted_saved","untrusted_transfer",
         "privileged_untrusted_download","untrusted_use",
         "privileged_untrusted_use","possible_privileged_untrusted_use"]
lines = [l for l in open(src, errors='replace').read().splitlines()
         if not l.startswith('CTLSPEC ')]
with open(dst, 'w') as f:
    f.write("\n".join(lines) + "\n")
    for p in props:
        f.write(f"INVARSPEC !{p};\n")
PYEOF
  printf 'read_model -i %s/%s.probe.smv\ngo_bmc\nbmc_pick_state -r\ncheck_invar_bmc_inc -a zigzag -k 40\nquit\n' "$OUT" "$id" > "$OUT/$id.nusmv.txt"
  timeout -k 5 600 NuSMV -source "$OUT/$id.nusmv.txt" > "$OUT/$id.probe.log" 2>&1
  local rc=$?
  echo "EXIT $rc" >> "$OUT/$id.probe.log"
  echo "DONE $id rc=$rc elapsed=$((SECONDS-t0))s"
}

DEADLINE=$((SECONDS+5100))   # 全体 85 分ガード
for spec in \
  "BASE-publish-alone:/repo/benchmarks/corpus-mut/BASE-publish-alone" \
  "oss-analytics-agent:/repo/benchmarks/corpus/oss-analytics-agent" \
  "oss-unity-mac:/repo/benchmarks/corpus/oss-unity-mac" \
  "oss-unity-windows:/repo/benchmarks/corpus/oss-unity-windows" \
  "BASE-unity-mac:/repo/benchmarks/corpus-mut-v4/BASE-unity-mac" \
  "POS-matrix-reroute:/repo/benchmarks/corpus-mut-v4/POS-matrix-reroute" \
  "NEG-matrix-keymismatch:/repo/benchmarks/corpus-mut-v4/NEG-matrix-keymismatch" \
  "POS-reroute-unity:/repo/benchmarks/corpus-mut/POS-reroute-unity" \
  "NEG-reroute-keymismatch:/repo/benchmarks/corpus-mut/NEG-reroute-keymismatch" \
  "NEG-scope-pr-direct:/repo/benchmarks/corpus-mut/NEG-scope-pr-direct" \
  "NEG-trusted-source:/repo/benchmarks/corpus-mut/NEG-trusted-source" \
  "oss-analytics-agent-full:/repo/benchmarks/corpus/oss-analytics-agent-full" \
; do
  id="${spec%%:*}"; dir="${spec#*:}"
  if [ $SECONDS -ge $DEADLINE ]; then echo "SKIPPED-BUDGET $id"; continue; fi
  run_one "$id" "$dir"
done
echo "ALL-FINISHED elapsed=${SECONDS}s"
