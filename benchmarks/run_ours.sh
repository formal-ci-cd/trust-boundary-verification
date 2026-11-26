#!/usr/bin/env bash
# 同じ corpus/ 入力へこの研究の検証器を走らせ results/ours/<id>.json に保存する.
# 使い方: bash benchmarks/run_ours.sh [構成id ...]  （省略時は corpus 全体）
set -uo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
CORPUS="${CORPUS_DIR:-$ROOT/benchmarks/corpus}"
CORPUS_C="/repo${CORPUS#"$ROOT"}"
mkdir -p "$ROOT/benchmarks/results/ours"
SELECTED=("$@")
ids() {
  if [ ${#SELECTED[@]} -gt 0 ]; then printf '%s\n' "${SELECTED[@]}"
  else for d in "$CORPUS"/*/; do basename "$d"; done; fi
}
for id in $(ids); do
  dir="$CORPUS/$id"
  [ -d "$dir/.github/workflows" ] || { echo "スキップ（corpusにない）: $id"; continue; }
  out="$ROOT/benchmarks/results/ours/$id.json"
  [ -s "$out" ] && { echo "既存: $id"; continue; }
  EV_MEMORY_LIMIT=6g docker compose -f "$ROOT/compose.yaml" -f "$ROOT/compose.overnight.yaml" \
    run --rm -T --no-deps dev bash -c "
      set -uo pipefail
      cd /repo
      ymls=\$(ls ${CORPUS_C}/$id/.github/workflows/*.yml | sort)
      /tmp/target/debug/workflow-smv compile \$ymls --output /tmp/m.smv > /tmp/compile.log 2>&1 || { echo '{\"status\":\"compile-failed\"}' > /repo/benchmarks/results/ours/$id.json; exit 0; }
      timeout 300 /tmp/target/debug/workflow-smv verify /tmp/m.smv --log /tmp/check.log --timeout 240 > /tmp/r.json 2>/dev/null
      rc=\$?
      if [ \$rc -ne 0 ]; then
        { echo '{\"status\":\"verify-failed-or-timeout\",\"rc\":'\$rc',\"error_tail\":';
          python3 -c 'import json,sys; print(json.dumps(open(\"/tmp/check.log\",errors=\"replace\").read()[-400:]))' 2>/dev/null || echo '""';
          echo '}'; } > /repo/benchmarks/results/ours/$id.json;
      else cp /tmp/r.json /repo/benchmarks/results/ours/$id.json; fi
    " 2>/dev/null
  echo "完了: $id -> $(head -c 120 "$out" 2>/dev/null | tr -d '\n')"
done
