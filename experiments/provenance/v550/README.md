# 文字クラスと除外を実機で照合した結果

**同一の実行内で，5種類の指定が同じ1ファイルを取り出し，全除外の1指定は空の警告になった．** 第547回のモデル内で見つけた違いを受け，実測に先立ち ace3dcb で[期待](plan.md)と[YAML](selection.yml)を固定した．合成の回帰試験と，実サービスで観測した事実を分ける．

|保存に使う文字列|さらに除外するもの|実際のZIP|受信して読み取った内容|
|---|---|---|---|
|dist/[cd].txt|dist/c.txt|d.txt のみ|NOTE-D|
|dist/[dc].txt|dist/c.txt|d.txt のみ|NOTE-D|
|dist/?.txt|dist/c.txt|d.txt のみ|NOTE-D|
|dist/**/?.txt|dist/c.txt|d.txt のみ|NOTE-D|
|dist/[!c].txt|dist/c.txt|d.txt のみ|NOTE-D|
|dist/[cd].txt|dist/c.txt と dist/d.txt|保存なし|取得対象外|

実験専用の非公開リポジトリの別ブランチに対するpush 1回，2ジョブ，利用者が記述した19ステップ．公式ActionはSHAで固定．送信の準備で生成したのはテキスト2個である．チェックアウトや受信ファイルの実行はしていない．5世代の異なるIDを確認し，送信ログ・一覧・受信ログと，ダウンロードしたZIPの実バイトを照合した．IDとリポジトリ名は公表しない．

[匿名の観測値](observed.json)と[モデルの結果](results.json)を照合した．検査式は全ジョブ成功，全ステップのoutcomeとconclusion，5世代の存在・受信，対応する5パスの存在・共有属性・内容と，全除外の世代が存在しないことを一つの論理積にした．この条件に到達し，照合項目が異なる終端と全除外の保存には不達．生成SMVと照会結果を2回再現した．

**限界**　ZIPの一覧と内容は実測．SMVが照合するファイルは追跡した具体名に限る．全ての実ファイルが列挙できたこと，未知処理の全出力，権限差のある外部forkの実行をこの試験は検証しない．先行15組は異なるrunの組であり，本試験を16組目とは数えない．

```sh
V=experiments/provenance/v550
python3 -B "$V/check550.py"
python3 -B "$V/check550.py" target/release/workflow-smv outputs/new-550
```

原記録がある場合のみ，対象ブランチのcheckout，run.json，jobs.json，artifacts.json，logs.zip，item-ID.zip を一つの作業先に揃え，`python3 -B "$V/check550.py" --observe "$PRIVATE" | cmp - "$V/observed.json"` を使う．
