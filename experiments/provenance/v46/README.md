# 第46回　公式Actionの版と入力の違い

[第42回の未対応](locations.json)のうち契約の不足28か所を分類した．既存の参照と同じコミットを指す1件と，版別に扱う必要のある2件について対応を追加した．

|対象|変換規則|
|---|---|
|[upload-artifact v7.0.0](https://github.com/actions/upload-artifact/tree/bbbca2ddaa5d8feaa63e36b76fdaad77386f024f)|登録済みの固定コミットと一致するため同じ規則を使う|
|[upload-artifact v4.3.5](https://github.com/actions/upload-artifact/blob/89ef406dd8d7e03cfd12d9e0a4a378f454709029/action.yml)|隠しファイルを含む．include-hidden-filesを指定した場合は無効であることを診断する．artifact-digestを出力しないので，取得IDの式で未定義出力として扱う|
|[upload-artifact/merge v4](https://github.com/actions/upload-artifact/tree/ea165f8d65b6e75b540449e92b4886f43607fa02/src/merge)|配置，結合，削除について既存の規則を使う．相対importの拡張子を除き照合した7ファイルは一致した．実行環境と依存パッケージを含む全面的な同値は主張しない|

登録したのは照合した版と固定SHAに限る．mainの8か所と旧世代17か所には契約を拡張していない．別の8か所の非圧縮指定は，アップロード時の名前や対象数，取得時の展開判定，応答ヘッダーによるファイル名が異なるため，通常のアーカイブと同じ扱いにしない．

[原本の照合記録](official-sources.json)・[小例](controls.json)・[統合版の集計](integrated.json)・[型の条件を加えた場合](conditional.json)

## 統合版での再検査

第44回の型の仮定は既定で無効．第45回の新しい依存表現も無効にして第47回の変更を含めた．第47回単独では第42回の1,000入力の集計は変わらなかった．第41回から全展開先で操作に対応する位置は781→802 / 1,028，直接呼出しがすべて揃う入力は218→230 / 316．従来の全対応781位置は維持した．一部のみ4，未対応116，入力拒否106．入力1,000件中935件で変換・階層展開まで完了した．

保存候補256入力，受信候補93入力，名前付き受信候補7入力である．受信候補93入力のうち型の仮定を置いて初めて名前を問えるものは26入力，残り60入力では引き続き名前が分からない．仮定なしで全対象位置と名前が揃うのは6入力．これらの数は到達件数を示さない．

XEONとiisec-mlの双方で，Rustの単体41件と回帰608件が通過し，既存の除外は2件．第44回の128条件と中継12条件，第45回の32例，今回の48模型（対象外対照12を含む，SATとBDDで各117回答）の集計SHAが両機で一致した．実行物のSHA256は `80a1f70bad512dce73b51e93caaed423679794d1916f420eeef7b92ec1f1523d`．

## 再現

第41回の成果物を V41，公式の固定原本の保存先を ARCHIVE，タグの照合表を TAGS に指定する．公式原本と実例の個票はリポジトリに含めていない．最初の照合と末尾の構造評価を省くと合成対照だけを実行できる．

~~~sh
set -eu
V=experiments/provenance
python3 "$V/v46/review.py" "$ARCHIVE" "$TAGS"
cargo build --release --locked --offline
B=target/release/workflow-smv
D=$(mktemp -d)
for f in '' --audit;do python3 "$V/v46/controls.py" "$B" "$D/refs" --variants $f;done
cmp "$D/refs/summary.json" "$V/v46/controls.json"
sh "$V/v42/census.sh" "$B" "$D/current" "$V41"
python3 "$V/v42/compare.py" "$V41" "$D/current" "$D/report.json"
cmp "$D/report.json" "$V/v46/integrated.json"
python3 "$V/v44/coverage.py" "$B" "$D/current" "$D/kind" --reference "$V/v46/integrated.json"
cmp "$D/kind/summary.json" "$V/v46/conditional.json"
~~~
