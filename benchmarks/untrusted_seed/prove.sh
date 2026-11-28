#!/usr/bin/env bash
# シード補題の機械検証: 構成ごとの untrusted 系不変条件 ∧(全変数 FALSE) を
# 1 本の INVARSPEC として k-induction (zigzag) で証明する。
# check.py が書き出した <probe>.smv.invariant.txt を入力に使う。
# 使い方: docker compose run --rm -T --no-deps dev bash -c 'cd /repo && bash benchmarks/untrusted_seed/prove.sh'
# 代替（Docker なしの Mac ローカル、2026-11-28 からの運用）:
#   seedinv 生成だけローカル python で行い、
#   /Applications/NuSMV-2.7.0-macos-universal/bin/NuSMV -source <id>.nusmv-local.txt
#   を直接実行（結果は dev イメージ 2.6.0 と同一判定・6/6 成立）。
set -uo pipefail
cd /repo
OUT=/repo/outputs/rust/seed-lemma
BIN=/tmp/target/debug/workflow-smv
mkdir -p "$OUT"

cargo build --locked 2>&1 | tail -2
sha256sum "$BIN" | head -c 96; echo

IDS="oss-unity-windows oss-unity-mac BASE-unity-mac BASE-publish-alone oss-analytics-agent NEG-trusted-source"

for id in $IDS; do
  SRC=/repo/outputs/rust/ours-bmc-2119832/$id.probe.smv
  INV=/repo/outputs/rust/ours-bmc-2119832/$id.probe.smv.invariant.txt
  [ -f "$SRC" ] && [ -f "$INV" ] || { echo "SKIP $id (no model/invariant)"; continue; }
  python3 - "$SRC" "$INV" "$OUT/$id.seedinv.smv" <<'PYEOF'
import sys
src, inv, dst = sys.argv[1:4]
conj = open(inv).read().strip()
lines = [l for l in open(src, errors="replace").read().splitlines()
         if not l.startswith("INVARSPEC")]
with open(dst, "w") as f:
    f.write("\n".join(lines) + "\n")
    f.write(f"INVARSPEC !({conj});\n")
PYEOF
  printf 'read_model -i %s/%s.seedinv.smv\ngo_bmc\nbmc_pick_state -r\ncheck_invar_bmc_inc -a zigzag -k 3\nquit\n' "$OUT" "$id" > "$OUT/$id.nusmv.txt"
  t0=$SECONDS
  timeout -k 5 600 NuSMV -source "$OUT/$id.nusmv.txt" > "$OUT/$id.prove.log" 2>&1
  rc=$?
  # zigzag の invariant 判定行は "-- invariant ... is true/false"（"holds" は出ない）。
  verdict=$(grep -cE "is true" "$OUT/$id.prove.log" || true)
  viol=$(grep -cE "is false|counterexample" "$OUT/$id.prove.log" || true)
  echo "PROVE $id rc=$rc true=$verdict false=$viol elapsed=$((SECONDS-t0))s"
done
echo ALL-FINISHED
