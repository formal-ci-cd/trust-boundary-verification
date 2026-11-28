#!/usr/bin/env bash
# corpus-pat（信頼境界違反パターン網羅・cache 選択機構と条件チャネル）BMC レーン。
# 手順は benchmarks/bmc_lane/run_v4bypass.sh（ours-bmc-v4bypass 世代）と同法:
#   compile → CTLSPEC 除去 + INVARSPEC !prop x7 →
#   NuSMV -source (go_bmc + bmc_pick_state -r + check_invar_bmc_inc -a zigzag -k 40)
# 差分: compile は --operation-outcome true（操作成功固定）。step 失敗→skip の
#   交絡を消し、選択機構（鍵順位/restore-keys/epoch/非上書き/scope/token/条件）だけを
#   判定対象にする。1 構成 timeout 300s、Mac Studio ローカル。
#   段階プローブ(aux)は object_N と member 旗の単条 INVARSPEC を k≤20 にかける。
# 出力: outputs/rust/corpus-pat/<id>.{smv,smv.map.json,probe.smv,probe.log,compile.log}
# ビルドは事前に: export CARGO_HOME=$PWD/.dsh-cargo-home && cargo build --locked
set -uo pipefail
REPO=/Users/bob/Documents/GitHub/trust-boundary-verification
cd "$REPO"
OUT="$REPO/outputs/rust/corpus-pat"
BIN="$REPO/target/debug/workflow-smv"
NUSMV=/Applications/NuSMV-2.7.0-macos-universal/bin/NuSMV
mkdir -p "$OUT"

[ -x "$BIN" ] || { echo "MISSING BIN $BIN (先に cargo build --locked)"; exit 1; }
shasum -a 256 "$BIN" | head -c 96; echo

run_one() {
  id=$1; dir=$2
  local t0=$SECONDS
  local ymls; ymls=$(ls "$dir"/.github/workflows/*.yml | sort)
  # workflow-smv compile は既存出力を拒否するため、同一実行内で再生成する
  rm -f "$OUT/$id.smv" "$OUT/$id.smv.map.json" "$OUT/$id.probe.smv"
  "$BIN" compile $ymls --output "$OUT/$id.smv" --operation-outcome true > "$OUT/$id.compile.log" 2>&1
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
  # Mac には timeout/gtimeout が無いので python subprocess で 300s ガード（超過は 124）
  python3 -c '
import subprocess, sys
try:
    p = subprocess.run(sys.argv[1:], timeout=300)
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
  # probe.smv の INVARSPEC 群を外して単条のみに置き、zigzag k≤20 にかける。
  local id=$1 label=$2; shift 2
  python3 - "$OUT/$id.probe.smv" "$OUT/$id.$label.smv" "$@" <<'PYEOF'
import sys
src, dst = sys.argv[1], sys.argv[2]
lines = [l for l in open(src, errors='replace').read().splitlines()
         if not l.startswith(('CTLSPEC ', 'INVARSPEC'))]
with open(dst, 'w') as f:
    f.write("\n".join(lines) + "\n")
    for spec in sys.argv[3:]:
        f.write(f"INVARSPEC {spec};\n")
PYEOF
  printf 'read_model -i %s/%s.%s.smv\ngo_bmc\nbmc_pick_state -r\ncheck_invar_bmc_inc -a zigzag -k 20\nquit\n' "$OUT" "$id" "$label" > "$OUT/$id.$label.nusmv.txt"
  python3 -c '
import subprocess, sys
try:
    p = subprocess.run(sys.argv[1:], timeout=300)
    sys.exit(p.returncode)
except subprocess.TimeoutExpired:
    sys.exit(124)
' "$NUSMV" -source "$OUT/$id.$label.nusmv.txt" > "$OUT/$id.$label.log" 2>&1
  local rc=$?
  echo "EXIT $rc" >> "$OUT/$id.$label.log"
  echo "AUX $id $label rc=$rc"
}

for spec in \
  "PAT-RANK-PREFIX" \
  "PAT-RKEYS-LATE" \
  "PAT-RKEYS-EARLY" \
  "PAT-EPOCH-A" \
  "PAT-EPOCH-B" \
  "PAT-VER-MISMATCH" \
  "PAT-SCOPE-PRI" \
  "PAT-NOOVERWRITE" \
  "PAT-MEMBER-FILTER" \
  "PAT-TOKEN" \
  "PAT-COND-FIRE" \
  "PAT-COND-NEG" \
; do
  id="$spec"; dir="benchmarks/corpus-pat/$id"
  run_one "$id" "$dir"
done

# 段階プローブ（object_N 存在と member 旗）。object 添字は compile 順
# （map.json objects 参照・README に対応表）。
# 非上書き/epoch 設計の直接証拠:
run_aux PAT-NOOVERWRITE save1 '!object_0'
run_aux PAT-NOOVERWRITE save2 '!object_1'
run_aux PAT-NOOVERWRITE coexist '!(object_0 & object_1)'
run_aux PAT-EPOCH-A save-evil '!object_1'
run_aux PAT-EPOCH-A save-trusted '!object_2'
run_aux PAT-EPOCH-B save-trusted '!object_1'
run_aux PAT-EPOCH-B save-evil '!object_2'
run_aux PAT-RKEYS-LATE save-both '!(object_1 & object_2)'
run_aux PAT-RKEYS-EARLY save-both '!(object_1 & object_2)'
run_aux PAT-SCOPE-PRI pr-save-exists '!object_0'
run_aux PAT-SCOPE-PRI main-save-exists '!object_1'
run_aux PAT-VER-MISMATCH cache-save-ok '!object_1'
run_aux PAT-TOKEN payload-exists '!object_1'
run_aux PAT-MEMBER-FILTER member-data-present '!object_1_member_v64617461_present'
run_aux PAT-MEMBER-FILTER obj-exists '!object_1'
run_aux PAT-COND-FIRE libs-c-saved '!object_1'
run_aux PAT-COND-NEG libs-c-saved '!object_1'
echo "ALL-FINISHED elapsed=${SECONDS}s"
