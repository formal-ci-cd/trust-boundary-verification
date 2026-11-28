#!/usr/bin/env bash
# corpus-gap（未確認パターン 4 項目 + 未網羅セル 3 項目）BMC レーン。
# 手順は benchmarks/bmc_lane/run_pat.sh と同法:
#   compile → CTLSPEC 除去 + INVARSPEC !prop ×7 →
#   NuSMV -source (go_bmc + bmc_pick_state -r + check_invar_bmc_inc -a zigzag -k 40)
# 差分:
#   - GAP-NEEDSFAIL-* は --operation-outcome true を付けない（成功固定を外し、
#     needs 失敗→skip 連鎖と operation_success 探索を同じ土俵で測る。exit 1 は
#     固定下でも失敗として残るが、登録どおり外して実測する）。
#   - GAP-DIGEST-SOURCE-* は --scenario .../scenario-files.json（file 内容候補 2 本）。
#   - GAP-BASESCOPE-* は --scenario .../scenario-{develop,main}.json（base/default
#     branch 固定。両構成の YAML は同一で scenario のみ異なる）。
#   - aux 段階プローブは tools/gap_aux.py が map.json から変数名を解決して k≤20 にかける。
# 出力: outputs/rust/corpus-gap/<id>.{smv,smv.map.json,probe.smv,probe.log,compile.log,...}
# ビルドは事前に: export CARGO_HOME=$PWD/.dsh-cargo-home && cargo build --locked
set -uo pipefail
REPO=/Users/bob/Documents/GitHub/trust-boundary-verification
cd "$REPO"
OUT="$REPO/outputs/rust/corpus-gap"
BIN="$REPO/target/debug/workflow-smv"
NUSMV=/Applications/NuSMV-2.7.0-macos-universal/bin/NuSMV
mkdir -p "$OUT"

[ -x "$BIN" ] || { echo "MISSING BIN $BIN (先に cargo build --locked)"; exit 1; }
shasum -a 256 "$BIN" | head -c 96; echo

run_one() {
  id=$1; dir=$2; shift 2
  # GAP_IDS="id1 id2" で対象を絞れる（既定は全件=従来動作。既存ログの mtime 証拠を守るため
  # 追測定では新 id だけ実行する）。
  if [ -n "${GAP_IDS:-}" ]; then
    case " ${GAP_IDS} " in
      *" ${id} "*) ;;
      *) return 0 ;;
    esac
  fi
  local t0=$SECONDS
  local ymls; ymls=$(ls "$dir"/.github/workflows/*.yml | sort)
  # workflow-smv compile は既存出力を拒否するため、同一実行内で再生成する
  rm -f "$OUT/$id.smv" "$OUT/$id.smv.map.json" "$OUT/$id.probe.smv"
  "$BIN" compile $ymls --output "$OUT/$id.smv" "$@" > "$OUT/$id.compile.log" 2>&1
  local crc=$?
  echo "COMPILE $id rc=$crc"
  [ $crc -ne 0 ] && { cat "$OUT/$id.compile.log"; return 0; }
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

run_one GAP-TAMPER          benchmarks/corpus-gap/GAP-TAMPER          --operation-outcome true
run_one GAP-TAMPER-DERIVED  benchmarks/corpus-gap/GAP-TAMPER-DERIVED  --operation-outcome true
run_one GAP-DIGEST-SOURCE-a benchmarks/corpus-gap/GAP-DIGEST-SOURCE-a --operation-outcome true --scenario benchmarks/corpus-gap/GAP-DIGEST-SOURCE-a/scenario-files.json
run_one GAP-DIGEST-SOURCE-b benchmarks/corpus-gap/GAP-DIGEST-SOURCE-b --operation-outcome true --scenario benchmarks/corpus-gap/GAP-DIGEST-SOURCE-b/scenario-files.json
run_one GAP-REPLACE-replace benchmarks/corpus-gap/GAP-REPLACE-replace --operation-outcome true
run_one GAP-REPLACE-derive  benchmarks/corpus-gap/GAP-REPLACE-derive  --operation-outcome true
run_one GAP-CACHE2ART-pr    benchmarks/corpus-gap/GAP-CACHE2ART-pr    --operation-outcome true
run_one GAP-CACHE2ART-open  benchmarks/corpus-gap/GAP-CACHE2ART-open  --operation-outcome true
run_one GAP-COND-SAVE-FIRE  benchmarks/corpus-gap/GAP-COND-SAVE-FIRE  --operation-outcome true
run_one GAP-COND-SAVE-NEG   benchmarks/corpus-gap/GAP-COND-SAVE-NEG   --operation-outcome true
run_one GAP-BASESCOPE-develop benchmarks/corpus-gap/GAP-BASESCOPE-develop --operation-outcome true --scenario benchmarks/corpus-gap/GAP-BASESCOPE-develop/scenario-develop.json
run_one GAP-BASESCOPE-main  benchmarks/corpus-gap/GAP-BASESCOPE-main  --operation-outcome true --scenario benchmarks/corpus-gap/GAP-BASESCOPE-main/scenario-main.json
run_one GAP-NEEDSFAIL-fail  benchmarks/corpus-gap/GAP-NEEDSFAIL-fail
run_one GAP-NEEDSFAIL-ok    benchmarks/corpus-gap/GAP-NEEDSFAIL-ok
run_one GAP-SELFDEF-ON      benchmarks/corpus-gap/GAP-SELFDEF-ON      --operation-outcome true --scenario benchmarks/corpus-gap/GAP-SELFDEF-ON/scenario-files.json
run_one GAP-SELFDEF-OFF     benchmarks/corpus-gap/GAP-SELFDEF-OFF     --operation-outcome true --scenario benchmarks/corpus-gap/GAP-SELFDEF-OFF/scenario-files.json
run_one GAP-DIGESTPOST-GUARD   benchmarks/corpus-gap/GAP-DIGESTPOST-GUARD   --operation-outcome true --scenario benchmarks/corpus-gap/GAP-DIGESTPOST-GUARD/scenario-files.json
run_one GAP-DIGESTPOST-NOGUARD benchmarks/corpus-gap/GAP-DIGESTPOST-NOGUARD --operation-outcome true --scenario benchmarks/corpus-gap/GAP-DIGESTPOST-NOGUARD/scenario-files.json

python3 tools/gap_aux.py "$OUT" "$NUSMV"
echo "ALL-FINISHED elapsed=${SECONDS}s"
