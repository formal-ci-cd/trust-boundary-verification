#!/usr/bin/env bash
# 同じ corpus/ 入力へこの研究の検証器を走らせ results/ours/<id>.json に保存する.
#
# 来歴（provenance）: 生成した JSON には必ず `_provenance` を merge する.
#   binary_sha256      … 検証器バイナリ（コンテナ内 /tmp/target/debug/workflow-smv）の sha256.
#                        docker compose が起動できず取得できない環境では "unavailable" を記録.
#   corpus_tree_sha256 … 入力 corpus の正規化ハッシュ
#                        （corpus 直下から .github/workflows/*.yml を sha256（パス+内容）し、
#                         行ソート後にまとめて sha256。find … | sort | shasum -a 256 相当）.
#   model_sha256       … compile 後の SMV（/tmp/m.smv）の sha256. compile 失敗時 "unavailable".
#   generated_at       … 生成時刻（UTC ISO8601）.
#
# 既存 JSON の再利用条件: OURS_FORCE=1 で無条件再実行. そうでなければ
#   「JSON が空でない」かつ「_provenance がある」かつ「binary_sha256 と
#    corpus_tree_sha256 が現環境の値と一致（どちらも unavailable でない）」だけ.
#   provenance 欠落（legacy）・不一致・バイナリ sha が unavailable は再実行する.
#   モデル sha は compile するまで分からないため、再利用判定はバイナリと入力の
#   2 要素照合（モデルはバイナリ+入力の決定的な函数である前提）.
#
# 使い方: bash benchmarks/run_ours.sh [構成id ...]  （省略時は corpus 全体）
set -uo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
CORPUS="${CORPUS_DIR:-$ROOT/benchmarks/corpus}"
CORPUS_C="/repo${CORPUS#"$ROOT"}"
OURS_FORCE="${OURS_FORCE:-0}"
mkdir -p "$ROOT/benchmarks/results/ours"
SELECTED=("$@")
ids() {
  if [ ${#SELECTED[@]} -gt 0 ]; then printf '%s\n' "${SELECTED[@]}"
  else for d in "$CORPUS"/*/; do basename "$d"; done; fi
}

# 入力 corpus の正規化ハッシュ（host 側。パスは corpus 直下基準で正規化）
corpus_tree_sha() {
  local h=""
  if command -v shasum >/dev/null 2>&1; then
    h=$(cd "$CORPUS" && find . -type f -path '*/.github/workflows/*.yml' -exec shasum -a 256 {} \; | sort | shasum -a 256 | awk '{print $1}')
  elif command -v sha256sum >/dev/null 2>&1; then
    h=$(cd "$CORPUS" && find . -type f -path '*/.github/workflows/*.yml' -exec sha256sum {} \; | sort | sha256sum | awk '{print $1}')
  fi
  printf '%s' "${h:-unavailable}"
}
CORPUS_SHA=$(corpus_tree_sha)

# 検証器バイナリの sha256（host 側から短いコンテナ起動で取得する。docker 不可・
# バイナリ不在なら "unavailable"。この値で既存 JSON の再利用可否を決める）
BIN_SHA=$(EV_MEMORY_LIMIT=2g docker compose -f "$ROOT/compose.yaml" -f "$ROOT/compose.overnight.yaml" \
  run --rm -T --no-deps dev bash -c "sha256sum /tmp/target/debug/workflow-smv 2>/dev/null | awk '{print \$1}'" 2>/dev/null)
BIN_SHA="${BIN_SHA:-unavailable}"
echo "provenance 現環境: binary=${BIN_SHA:0:16}… corpus_tree=${CORPUS_SHA:0:16}…"

# 再利用可否: 0=再利用可（provenance 一致） 1=再実行
reuse_ok() {
  [ "$OURS_FORCE" = "1" ] && return 1
  [ -s "$1" ] || return 1
  [ "$BIN_SHA" != "unavailable" ] || return 1
  python3 - "$1" "$BIN_SHA" "$CORPUS_SHA" <<'PY'
import json, sys
try:
    prov = json.load(open(sys.argv[1], encoding="utf-8")).get("_provenance")
except Exception:
    sys.exit(1)
if not isinstance(prov, dict):
    sys.exit(1)  # legacy（provenance 欠落）→ 再実行
if prov.get("binary_sha256") != sys.argv[2]:
    sys.exit(1)
if prov.get("corpus_tree_sha256") != sys.argv[3]:
    sys.exit(1)
sys.exit(0)
PY
}

for id in $(ids); do
  dir="$CORPUS/$id"
  [ -d "$dir/.github/workflows" ] || { echo "スキップ（corpusにない）: $id"; continue; }
  out="$ROOT/benchmarks/results/ours/$id.json"
  if reuse_ok "$out"; then echo "既存再利用（provenance一致）: $id"; continue; fi
  [ -s "$out" ] && echo "再実行（provenance不一致・欠落・forced）: $id"
  EV_MEMORY_LIMIT=6g docker compose -f "$ROOT/compose.yaml" -f "$ROOT/compose.overnight.yaml" \
    run --rm -T --no-deps dev bash -c "
      set -uo pipefail
      cd /repo
      bsha=\$(sha256sum /tmp/target/debug/workflow-smv 2>/dev/null | awk '{print \$1}')
      [ -n \"\$bsha\" ] || bsha=unavailable
      ymls=\$(ls ${CORPUS_C}/$id/.github/workflows/*.yml | sort)
      if ! /tmp/target/debug/workflow-smv compile \$ymls --output /tmp/m.smv > /tmp/compile.log 2>&1; then
        echo '{\"status\":\"compile-failed\"}' > /tmp/out.json
        msha=unavailable
      else
        msha=\$(sha256sum /tmp/m.smv 2>/dev/null | awk '{print \$1}')
        [ -n \"\$msha\" ] || msha=unavailable
        timeout 300 /tmp/target/debug/workflow-smv verify /tmp/m.smv --log /tmp/check.log --timeout 240 > /tmp/r.json 2>/dev/null
        rc=\$?
        if [ \$rc -ne 0 ]; then
          { echo '{\"status\":\"verify-failed-or-timeout\",\"rc\":'\$rc',\"error_tail\":';
            python3 -c 'import json,sys; print(json.dumps(open(\"/tmp/check.log\",errors=\"replace\").read()[-400:]))' 2>/dev/null || echo null;
            echo '}'; } > /tmp/out.json;
        else cp /tmp/r.json /tmp/out.json; fi
      fi
      # 結果 JSON（verify 済み・失敗系を問わず）へ provenance を merge
      python3 - \"\$bsha\" \"${CORPUS_SHA}\" \"\$msha\" <<'PY' || true
import json, sys, datetime
b, c, m = sys.argv[1:4]
try:
    d = json.load(open('/tmp/out.json', encoding='utf-8'))
except Exception:
    sys.exit(0)
d['_provenance'] = {
    'binary_sha256': b,
    'corpus_tree_sha256': c,
    'model_sha256': m,
    'generated_at': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
}
json.dump(d, open('/tmp/out.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
PY
      cp /tmp/out.json /repo/benchmarks/results/ours/$id.json
    " 2>/dev/null
  echo "完了: $id -> $(head -c 120 "$out" 2>/dev/null | tr -d '\n')"
done
