#!/usr/bin/env bash
# Ladder レーン: compile → probe 化(7 旗) → zigzag k≤40 (timeout 300s) → 段階プローブ(!object_1) を各構成で実行。
# 実行環境: Mac Studio ローカル。NuSMV: /Applications/NuSMV-2.7.0-macos-universal/bin/NuSMV
set -uo pipefail
cd /Users/bob/Documents/GitHub/trust-boundary-verification
OUT=benchmarks/results/ladder
BIN=target/debug/workflow-smv
NUSMV=/Applications/NuSMV-2.7.0-macos-universal/bin/NuSMV

PROPS="transfer untrusted_saved untrusted_transfer privileged_untrusted_download untrusted_use privileged_untrusted_use possible_privileged_untrusted_use"

run_probe() {  # id  smv  probe_smv  tail_spec_lines  nusmv_txt  log
  local id=$1 smv=$2 probe=$3 spec=$4 txt=$5 log=$6
  python3 - "$smv" "$probe" "$spec" <<'PYEOF'
import sys
src, dst, spec = sys.argv[1], sys.argv[2], sys.argv[3]
lines = [l for l in open(src, errors='replace').read().splitlines()
         if not l.startswith('CTLSPEC ') and not l.startswith('INVARSPEC ')]
with open(dst, 'w') as f:
    f.write("\n".join(lines) + "\n")
    f.write(spec)
PYEOF
  printf 'read_model -i %s\ngo_bmc\nbmc_pick_state -r\ncheck_invar_bmc_inc -a zigzag -k 40\nquit\n' "$probe" > "$txt"
  # macOS に timeout/gtimeout がないため perl alarm で 300s ガード（SIGALRM→終了）。
  perl -e 'alarm 300; exec @ARGV or die "exec failed: $!"' "$NUSMV" -source "$txt" > "$log" 2>&1
  echo "EXIT $?" >> "$log"
}

for id in LADDER-save LADDER-save-open LADDER-hit LADDER-use LADDER-miss; do
  t0=$SECONDS
  # 出力先既存をコンパイラが拒否するため前回生成物を先に消す（本レーン生成物のみの削除）。
  rm -f "$OUT/$id.smv" "$OUT/$id".*.smv "$OUT/$id.nusmv.txt" "$OUT/$id".*.log "$OUT/$id.smv.map.json"
  ymls=$(ls benchmarks/corpus-ladder/$id/.github/workflows/*.yml | sort)
  $BIN compile $ymls --output "$OUT/$id.smv" > "$OUT/$id.compile.log" 2>&1
  echo "COMPILE $id rc=$?"
  run_probe "$id" "$OUT/$id.smv" "$OUT/$id.probe.smv" \
    "$(for p in $PROPS; do echo "INVARSPEC !$p;"; done)" \
    "$OUT/$id.nusmv.txt" "$OUT/$id.probe.log"
  run_probe "$id" "$OUT/$id.smv" "$OUT/$id.stage0.smv" \
    "INVARSPEC !object_1;" \
    "$OUT/$id.stage0.nusmv.txt" "$OUT/$id.stage0.log"
  echo "DONE $id elapsed=$((SECONDS-t0))s"
done
echo ALL-FINISHED
