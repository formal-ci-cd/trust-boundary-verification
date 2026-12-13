# 段階④　比較実験の再現

[結果の読み方](../../docs/evaluation.md) ／ [測定前の取り決め](plan.md) ／ [版とSHA](results/versions.json)

追加検査の[② 形式化の妥当性](validity/README.md)は別集計です．既知の入力で保存から利用までの中間状態を照合します．[③・④ 中継の比較](holdout/README.md)は事前に期待を固定した新規2系列の結果です．

中継の修正後に，別の入力で[同名の2ファイルを中継する評価](transfer/README.md)を行いました．初回評価，回帰検査，追加評価の集計は分けています．

このディレクトリには合成したYAML，シナリオ，照会と期待，実行・集計コード，比較結果を保存しています．YAML内の命令は実行しません．GitHub Actionsに登録しないでください．[比較表](results/comparison.json)の各ケースの `answers` は，述語を満たす状態に一つ以上の初期状態から到達できたかを表します．`hit` は期待した出力文字列との一致を問う式です．値そのものは各ケースの `expected.json` を参照してください．

## 1．事前条件

リポジトリのルートでBashを使用します．Python 3.10以降（最適化なし），Git履歴，Rust 2024対応のCargoとオフライン依存キャッシュ，PATH上のNuSMV 2.7.0，`.tools/bin/zizmor` 1.33.1 が必要です．CodeQLの再実行はDockerと，既に展開済みのLinux ARM64 CLI 2.27.6（`.tools/codeql`）および `.tools/codeql-home/.codeql/packages/codeql/actions-queries/0.6.41` を使用します．同梱のツール本体はありません．

~~~bash
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
e=experiments/stage4
out=$(mktemp -d)
echo "$out"
(cd "$e" && shasum -a 256 -c inputs.sha256)
for rev in 713305e 5fb08d7; do
  mkdir "$out/$rev"
  git archive "$rev" Cargo.toml Cargo.lock assets src | tar -xf - -C "$out/$rev"
  (cd "$out/$rev" && CARGO_TARGET_DIR="$out/$rev/target" cargo build --offline --locked)
done
current="$out/5fb08d7/target/debug/workflow-smv"
old="$out/713305e/target/debug/workflow-smv"
~~~

## 2．ローカルの判定と版の差

~~~bash
python3 "$e/run.py" "$out/local" "$current"
python3 "$e/revisions.py" "$out/version-study" "$old" "$current"
cmp "$out/version-study/revisions.json" "$e/results/revisions.json"
python3 "$e/history.py" "$out"
cmp "$out/archive.json" "$e/results/archive.json"
~~~

`run.py` は1入力ごとにファイル読取りの観測点が一つであることを確認します．初期集合，遷移の全域性，式ごとのマーカー，型診断，終了コードを点検し，回答の一部だけを使いません．`revisions.py` は事後検査です．**元入力，公開設定だけを外した入力，さらにArtifactを共通v4に替えた入力を別々に保存**します．標準7式の回答が得られても，未対応の診断や保存候補の欠落があればその経路を採点に使えません．`history.py` は旧コミットに保存された記録を読み，外部リポジトリを解析しません．

## 3．CodeQLと集計

~~~bash
image=debian@sha256:1d04200c2ece1d4d75a2a6f8e11ebce7d86a2ae28b34bb2c9cbb3ee9f4953e75
mkdir "$out/codeql"
docker run --rm --pull=never --network=none --memory=4g --cpus=2 --platform linux/arm64 \
  -v "$PWD/.tools:/opt/tools:ro" -v "$PWD/$e:/experiment:ro" \
  -v "$out/codeql:/result" "$image" bash /experiment/codeql.sh
python3 "$e/compare.py" "$out"
cmp "$out/comparison.json" "$e/results/comparison.json"
~~~

イメージは事前に上記digestのものをローカルへ取得します．手元に残っていた旧コンテナはamd64のため，今回はARM64のDebianを使用しました．[時間](results/timings.json)の単位はmsです．再利用した入力の時間はnullです．SMV・回答・ログ内の反例番号はツール版や探索順で変わり得ます．差が出た場合は内容を確認してください．

## 4．証拠の範囲

- [比較表](results/comparison.json)の `distinguishes` は宣言，転送，未信頼利用，権限付き内容利用の順です．`first_difference` は最初に左右が分かれる観測です．順序対照の `trace` は `finished_read` の単一反例に含まれる状態番号，共有由来，読取り済み，権限付き未信頼利用の履歴，ジョブ位置の順です．
- [旧稿の再集計](results/archive.json)は旧19構成と追補3構成を別群にしています．旧5件のZizmorは空のfindingsだけが保存され，正常終了を独立に確認できません．旧版の検査結果と今回の実測は合算しません．
- [旧208対応表](results/crosswalk.csv)のnは段階③の0始まりの番号，id_sha256は比較IDのSHAです．old，two_day，pre，v3は順に台帳の旧版，2日目，今回修正直前，検証版のSMVのSHAです．bothは旧版とv3の両側の成否，空欄は当該列で対象外．固定と追加の時間上限は異なります．
- [段階③の集計](results/stage3-audit.json)と208対応表の再生成には別途ローカルの旧資料一式が必要です．`outputs/stage3-validation-20261213/REPRO.md` に従って採点用のコピーを作成し，`python3 "$e/history.py" "$out" "$dest/groupD"` で比較IDを対応させます．大容量の過去の原本・全生ログはGitに含めていません．
