#!/usr/bin/env bash
# key 鎖補題 4 本の共通入口: 元モデルのハッシュ検査 → 不変条件再生成 →
# INIT 充足プローブ → NuSMV 再実行 → マニフェスト (keychain_manifest.json)。
# 証明の対象は保存済み有限モデル（probe.smv、ハッシュはマニフェストに記録）。
# HEAD 再コンパイルモデルへの再適用は、probe を差し替えて本スクリプトを
# 走らせたときの話になる（その場合は旧ハッシュとの差分を正直に記録する）。
set -uo pipefail
cd "$(dirname "$0")"
REPO=/Users/bob/Documents/GitHub/trust-boundary-verification
OUT=$REPO/outputs/rust/keychain
NUSMV=/Applications/NuSMV-2.7.0-macos-universal/bin/NuSMV
CIDS="oss-analytics-agent-full NEG-matrix-keymismatch POS-matrix-reroute-dl POS-matrix-reroute NEG-matrix-keymismatch-v4b"

mkdir -p "$OUT"
python3 gen_keychain.py || { echo GEN-FAILED; exit 1; }

: > "$OUT/manifest_entries.jsonl"
overall=0
for cid in $CIDS; do
  model=$(python3 - "$cid" <<'PY'
import sys; sys.path.insert(0, ".")
import gen_keychain as g
print(g.CONFIG[sys.argv[1]]["model"])
PY
)
  [ -f "$model" ] || { echo "MISSING MODEL $cid"; overall=1; continue; }
  msha=$(shasum -a 256 "$model" | cut -d" " -f1)
  fsha=$(shasum -a 256 "$cid.keychain.smv" | cut -d" " -f1)

  # INIT 充足プローブ: INVARSPEC FALSE が 1 状態で反例 (is false) ⇔ 初期状態が存在
  sed "/^INVARSPEC/d" "$cid.keychain.smv" > "$OUT/$cid.initsat.smv"
  echo "INVARSPEC FALSE;" >> "$OUT/$cid.initsat.smv"
  printf 'read_model -i %s\ngo_bmc\nbmc_pick_state -r\ncheck_invar_bmc_inc -a zigzag -k 0\nquit\n' "$OUT/$cid.initsat.smv" > "$OUT/$cid.initsat.nusmv.txt"
  "$NUSMV" -source "$OUT/$cid.initsat.nusmv.txt" > "$OUT/$cid.initsat.log" 2>&1
  initsat=$(grep -cE "invariant FALSE +is false" "$OUT/$cid.initsat.log" || true)

  "$NUSMV" -source "$cid.keychain.nusmv.txt" > "$OUT/$cid.keychain.log" 2>&1
  p1=$(grep -cE "invariant kc_aux +is true" "$OUT/$cid.keychain.log" || true)
  p2=$(grep -cE "invariant \(*kc_aux &.*is true" "$OUT/$cid.keychain.log" || true)
  pf=$(grep -cE "is false" "$OUT/$cid.keychain.log" || true)
  nusmv_ver=$("$NUSMV" -version 2>/dev/null | head -1 | tr -d '\r')

  python3 - "$cid" "$model" "$msha" "$fsha" "$initsat" "$p1" "$p2" "$pf" "$nusmv_ver" <<'PY'
import json, sys, datetime
cid, model, msha, fsha, initsat, p1, p2, pf, ver = sys.argv[1:10]
entry = {
  "case": cid, "model": model, "model_sha256": msha, "keychain_sha256": fsha,
  "init_satisfied": initsat == "1",
  "P1_aux_inductive_is_true": int(p1), "P2_bundle_and_not_latches_is_true": int(p2),
  "unexpected_is_false": int(pf), "nusmv": ver,
  "verdict": "proven-unreachable" if (int(p1)==1 and int(p2)>=1 and int(pf)==0 and initsat=="1") else "NOT-PROVEN",
  "utc": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
}
with open("/Users/bob/Documents/GitHub/trust-boundary-verification/outputs/rust/keychain/manifest_entries.jsonl", "a") as f:
    f.write(json.dumps(entry, ensure_ascii=False) + "\n")
print(f"{cid}: {entry['verdict']} (P1={p1} P2={p2} false={pf} init={initsat})")
PY
  [ "$p1" = "1" ] && [ "$p2" -ge 1 ] && [ "$pf" = "0" ] && [ "$initsat" = "1" ] || overall=1
done

python3 - <<'PY'
import json
entries = [json.loads(l) for l in open("/Users/bob/Documents/GitHub/trust-boundary-verification/outputs/rust/keychain/manifest_entries.jsonl")]
json.dump({"scope": "saved finite probe models (hash-pinned); proofs are k-induction (zigzag k<=5) on the invariant bundle kc_aux and kc_aux & !latches",
           "proofs": entries},
          open("/Users/bob/Documents/GitHub/trust-boundary-verification/outputs/rust/keychain/keychain_manifest.json", "w"),
          ensure_ascii=False, indent=1)
print("MANIFEST WRITTEN", len(entries))
PY
echo "RUN-ALL overall=$overall"
exit $overall
