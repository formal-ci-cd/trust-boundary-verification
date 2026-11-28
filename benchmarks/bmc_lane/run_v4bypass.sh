#!/usr/bin/env bash
# v4 + cache-mode: write bypass コーパス（2026-11-28 A2 裁定対応、再生成後）の
# BMC 再実測レーン。手順は run_all.sh（ours-bmc-2119832 世代）と同法:
#   compile → CTLSPEC 除去 + INVARSPEC !prop x7 →
#   NuSMV -source (go_bmc + bmc_pick_state -r + check_invar_bmc_inc -a zigzag -k 40)
# 差分: コンテナ不要の Mac Studio ローカル実行。NuSMV は 2.7.0
#   (/Applications/NuSMV-2.7.0-macos-universal/bin/NuSMV)。1 構成 timeout 600s。
# 出力: outputs/rust/ours-bmc-v4bypass/<id>.{smv,probe.smv,probe.log,compile.log}
# ビルドは事前に: export CARGO_HOME=$PWD/.dsh-cargo-home && cargo build --locked
set -uo pipefail
REPO=/Users/bob/Documents/GitHub/trust-boundary-verification
cd "$REPO"
OUT="$REPO/outputs/rust/ours-bmc-v4bypass"
BIN="$REPO/target/debug/workflow-smv"
NUSMV=/Applications/NuSMV-2.7.0-macos-universal/bin/NuSMV
mkdir -p "$OUT"

[ -x "$BIN" ] || { echo "MISSING BIN $BIN (先に cargo build --locked)"; exit 1; }
sha256sum "$BIN" | head -c 96; echo

run_one() {
  id=$1; dir=$2
  local t0=$SECONDS
  local ymls; ymls=$(ls "$dir"/.github/workflows/*.yml | sort)
  # workflow-smv compile は既存出力を拒否するため、同一実行内で再生成する
  rm -f "$OUT/$id.smv" "$OUT/$id.smv.map.json" "$OUT/$id.probe.smv"
  "$BIN" compile $ymls --output "$OUT/$id.smv" > "$OUT/$id.compile.log" 2>&1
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
  # Mac には timeout/gtimeout が無いので python subprocess で 600s ガード（超過は 124）
  python3 -c '
import subprocess, sys
try:
    p = subprocess.run(sys.argv[1:], timeout=600)
    sys.exit(p.returncode)
except subprocess.TimeoutExpired:
    sys.exit(124)
' "$NUSMV" -source "$OUT/$id.nusmv.txt" > "$OUT/$id.probe.log" 2>&1
  local rc=$?
  echo "EXIT $rc" >> "$OUT/$id.probe.log"
  echo "DONE $id rc=$rc elapsed=$((SECONDS-t0))s"
}

run_aux() {
  # 補助プローブ: <id> <ラベル> <INVARSPEC 本文...> → <id>.<label>.log
  # probe.smv の INVARSPEC 群を外して単条のみに置き、zigzag k≤12 にかける。
  local id=$1 label=$2; shift 2
  python3 - "$OUT/$id.probe.smv" "/tmp/v4b_aux_$id.smv" "$@" <<'PYEOF'
import sys
src, dst = sys.argv[1], sys.argv[2]
lines = [l for l in open(src, errors='replace').read().splitlines()
         if not l.startswith(('CTLSPEC ', 'INVARSPEC'))]
with open(dst, 'w') as f:
    f.write("\n".join(lines) + "\n")
    for spec in sys.argv[3:]:
        f.write(f"INVARSPEC {spec};\n")
PYEOF
  printf 'read_model -i /tmp/v4b_aux_%s.smv\ngo_bmc\nbmc_pick_state -r\ncheck_invar_bmc_inc -a zigzag -k 12\nquit\n' "$id" > "/tmp/v4b_aux_$id.txt"
  python3 -c '
import subprocess, sys
try:
    p = subprocess.run(sys.argv[1:], timeout=300)
    sys.exit(p.returncode)
except subprocess.TimeoutExpired:
    sys.exit(124)
' "$NUSMV" -source "/tmp/v4b_aux_$id.txt" > "$OUT/$id.$label.log" 2>&1
  local rc=$?
  echo "EXIT $rc" >> "$OUT/$id.$label.log"
  echo "AUX $id $label rc=$rc"
}

for spec in \
  "BASE-unity-mac:benchmarks/corpus-mut-v4/BASE-unity-mac" \
  "POS-matrix-reroute:benchmarks/corpus-mut-v4/POS-matrix-reroute" \
  "NEG-matrix-keymismatch:benchmarks/corpus-mut-v4/NEG-matrix-keymismatch" \
; do
  id="${spec%%:*}"; dir="$REPO/${spec#*:}"
  run_one "$id" "$dir"
done

# 段階確認: cache save 成立の直接証拠。object_1 = reroute の cache save 対象、
# object_1_untrusted = その由来旗。!（両方 TRUE）への反例 = 未信頼内容の保存が
# 到達（段階 1 成立）。download 単独（素朴）は候補 0 本で即証明的（NEG 側）。
for id in POS-matrix-reroute NEG-matrix-keymismatch; do
  run_aux "$id" stage '!(object_1 & object_1_untrusted)'
done
run_aux "NEG-matrix-keymismatch" dlnaive '!privileged_untrusted_download'
echo "ALL-FINISHED elapsed=${SECONDS}s"
