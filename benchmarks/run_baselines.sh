#!/usr/bin/env bash
# 比較対象ツール（ZizmorとCodeQLのactionsクエリ）を同じ入力へ走らせる.
# 入力は corpus/ へ1ファイル1構成で置く. 既存の corpus/ がなければ
# examples/ と公開OSS原本スナップショットから作って続ける.
# CodeQLは linux-arm64 バンドルを arm64 コンテナで原生実行する.
# 使い方: benchmarks/run_baselines.sh [構成id ...]  （省略時は全構成）
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
ZIZ="$ROOT/.tools/bin/zizmor"
CODEQL_IMAGE=tbv-codeql:local

if [ ! -x "$ZIZ" ]; then
  echo "Zizmorがない: .tools/bin/zizmor をインストールして再実行" >&2
  exit 1
fi

mkdir -p "$ROOT/benchmarks/results/zizmor" "$ROOT/benchmarks/results/codeql"
SELECTED=("$@")

# 1. コーパス生成（例: corpus/cache-positive/.github/workflows/producer.yml）
declare -a MAP=(
  "cache-positive examples/producer.yml examples/consumer.yml examples/download-only.yml"
  "artifact-positive examples/artifact-producer.yml examples/artifact-consumer.yml"
  "artifact-safe examples/artifact-safe-consumer.yml"
  "boundary-full examples/boundary-producer.yml examples/boundary-consumer.yml"
  "boundary-download-only examples/boundary-download-only.yml"
  "oss-analytics-agent outputs/rust/oss-evaluation-82f228b/public-samples/analytics-agent.yml"
  "oss-unity-windows outputs/rust/oss-evaluation-82f228b/public-samples/unity-builder.yml"
  "oss-unity-mac outputs/rust/oss-evaluation-82f228b/public-samples/unity-builder-mac.yml"
)
for entry in "${MAP[@]}"; do
  set -- $entry
  id=$1; shift
  [ -d "$ROOT/benchmarks/corpus/$id/.github/workflows" ] && continue
  for f in "$@"; do
    mkdir -p "$ROOT/benchmarks/corpus/$id/.github/workflows"
    cp "$ROOT/$f" "$ROOT/benchmarks/corpus/$id/.github/workflows/"
  done
done

mkdir -p "$ROOT/benchmarks/results/zizmor" "$ROOT/benchmarks/results/codeql"
run_one() {
  local id="$1" corpus="$ROOT/benchmarks/corpus/$1"
  [ -d "$corpus" ] || { echo "構成なし: $id" >&2; return 1; }
  # 2. Zizmor（ホスト原生バイナリ）
  if [ ! -s "$ROOT/benchmarks/results/zizmor/$id.json" ]; then
    "$ZIZ" --format json "$corpus" > "$ROOT/benchmarks/results/zizmor/$id.json" || true
  fi
  # 3. CodeQL（arm64コンテナ, codeql-homeへ公開クエリパッケージを保存）
  if [ ! -s "$ROOT/benchmarks/results/codeql/$id.sarif" ]; then
    docker run --rm --platform linux/arm64 \
      -v "$ROOT:/work" -v "$ROOT/.tools:/opt/tools" -w /work \
      -e HOME=/opt/tools/codeql-home \
      "$CODEQL_IMAGE" bash -c "
        set -euo pipefail
        export PATH=/opt/tools/codeql:\$PATH
        codeql database create /tmp/db --language=actions --source-root=/work/benchmarks/corpus/$id --overwrite
        codeql database analyze /tmp/db --download --format=sarif-latest \
          --output=/work/benchmarks/results/codeql/$id.sarif codeql/actions-queries
      "
  fi
  echo "完了: $id"
}

if [ ${#SELECTED[@]} -gt 0 ]; then
  for id in "${SELECTED[@]}"; do run_one "$id"; done
else
  for d in "$ROOT"/benchmarks/corpus/*/; do run_one "$(basename "$d")"; done
fi
