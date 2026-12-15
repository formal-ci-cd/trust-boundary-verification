# 再検証の手順

[結果](v2.md) ｜ [事前計画](plan-v2.md) ｜ [初回の環境](reproduce.md)

## 保存結果の確認

リポジトリ直下で `python3 -B experiments/provenance/test_v2.py` を実行する．公開集計の分母と異常系の検査である．生ログを保持している作業環境では下記でBDD，SAT，SARIF，集計と対応表を照合する．

~~~sh
python3 -B experiments/provenance/audit_v2.py outputs/provenance-v2
~~~

## 合成モデルの再生成

NuSMV 2.7.0，Rust，Python 3.11以降を使う．実験前のバイナリを作るためにgitから指定版のソースだけを一時ディレクトリへ展開する．新しい実行では出力ディレクトリを流用しない．

~~~bash
set -eu
export PYTHONDONTWRITEBYTECODE=1
P=experiments/provenance
V=$(mktemp -d)
mkdir "$V/base"
git archive a1774b2 Cargo.toml Cargo.lock src assets | tar -xf - -C "$V/base"
cargo build --offline --locked --manifest-path "$V/base/Cargo.toml"
cargo build --offline --locked --target-dir "$V/target"
B="$V/target/debug/workflow-smv"
OLD="$V/base/target/debug/workflow-smv"
python3 "$P/relay_inputs.py" "$V/relay"
python3 "$P/relay.py" "$V/relay" "$V/r1" "$B" "$OLD"
python3 "$P/relay_sat.py" "$V/r1" "$V/sat"
python3 "$P/intermediate.py" "$V/r1" "$V/intermediate"
python3 "$P/confirm_models.py" "$V" "$B" "$OLD" "$V/recompiled.json"
python3 "$P/twin_lineage.py" "$B" "$V/twins"
python3 "$P/twin_lineage.py" "$B" "$V/compact-twins" --compact
python3 "$P/publish.py" "$V/relay" "$V/publish" "$B" "$OLD"
~~~

元の計測は実装中のバイナリを段階別に使用した．記録は[集計のprimary.binaries，primary.recompiled](results/v2.json)を参照．最終実装は `eca2ac2`．168入力はこの版で旧版SMV・観測付きSMV・対応表・照会を再生成して照合した．バイナリ自体のハッシュはビルド位置や環境によって変わる．

## 比較

同じ `$V` を使う．CodeQL・zizmorは合成YAMLのみに適用する．CodeQLのイメージとパックは初回のものを使用する．

~~~bash
python3 "$P/tools_comparison.py" zizmor "$V/relay/cases" "$V/relay/tools"
docker run --rm --network=none --pull=never --memory=4g --cpus=2 --platform linux/arm64 \
  -v "$PWD/.tools:/opt/tools:ro" -v "$V/relay/tools/inputs:/inputs:ro" \
  -v "$PWD/experiments/stage4/holdout/codeql.sh:/codeql.sh:ro" \
  -v "$V/relay/tools/codeql:/results" \
  debian@sha256:1d04200c2ece1d4d75a2a6f8e11ebce7d86a2ae28b34bb2c9cbb3ee9f4953e75 bash /codeql.sh
python3 "$P/compare_v2.py" "$V/relay" "$V/comparison.json"
~~~

## 公開履歴の構造検査

[初回の公開履歴と標本](reproduce.md)から `$D/archive` の圧縮ファイル2本と `selection.json` を用意する．同一コミットの変更だけを配置する．外部リポジトリへの接続や入力YAMLの実行は行わない．

~~~bash
python3 "$P/neighbors.py" "$D/archive" "$V/neighbors.json"
python3 "$P/structure_v2.py" extract "$V" "$D/archive/workflows.tar.gz"
python3 "$P/structure_v2.py" "$B" "$V" "$V/normal"
python3 "$P/structure_v2.py" "$OLD" "$V" "$V/structure" --extend
python3 "$P/retry_v2.py" "$B" "$V" "$V/shared.jsonl"
python3 "$P/retry_v2.py" "$B" "$V" "$V/compact.jsonl" --compact
python3 "$P/retry_v2.py" "$B" "$V" "$V/save.jsonl" --compact --share-save --largest
python3 "$P/audit_v2.py" "$V" "$V/recomputed.json"
~~~

標準検査は同一の関連ファイルがないときに単独入力の結果を再利用する．`--extend` はJob上限で不受理のものだけを追加検査する．初回に20 GiBを超えて停止した標本番号238（0始まり）は再現時に巨大出力の再生成を省き，deferred-size と記録する．追試はファイル512 MiBまで，ローカルの構造照会はモデル128 MiB以下で90秒まで．打切りの結果は上書きしない．追加試行では終了コードも保存するようにした．初回の異常終了の正確な原因は特定できていない．リソース消費が大きいため計算機を共有する場合は同時実行を避ける．

[大規模モデルの追加検査](xeon_structure.sh)は標本番号238の圧縮したSMVを標準入力で受け取る．生成物のSHAを照合し，既存のLinux実行環境でオフライン実行する．ホストに送る必要のある入力はSMVだけである．初回と異なる環境・時間の独立した再試行として扱う．
