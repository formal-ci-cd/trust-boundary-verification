# 第92回　外部forkのPRに由来するファイルが復元されたか

**実行例**　NuSMV 2.7.0がPATH上にあり，リポジトリ直下で実行する場合．小さい合成YAMLだけを生成し，YAML内のstepは実行しない．

~~~sh
cargo build --release --locked
python3 experiments/provenance/v92/demo.py "$PWD/target/release/workflow-smv"
~~~

|生成側|媒体|受信側のcontents|取得|一般の配置|外部PR由来|外部PR由来かつ書込みあり|
|---|---|---|---|---|---|---|
|外部forkのPR|Artifact|write|有効|到達|到達|到達|
|外部forkのPR|Artifact|read|有効|到達|到達|不達|
|同じリポジトリのPR|Artifact|write|有効|到達|不達|不達|
|外部forkのPR|Artifact|write|無効|不達|不達|不達|
|外部forkのPR|Cache|write|有効|不達|不達|不達|
|mainのpush|Cache|write|有効|到達|不達|不達|

## 遷移に追加した条件

`--trace-run-pair 0:1` に `--trace-pr-placement any` を付けると外部PR由来の配置，`--trace-pr-placement contents-write` を付けるとその受信jobのcontents書込みも必要とする．指定なしでは従来の主式を維持する．

- [実装](../../../src/compiler/run_pair.rs)は対象ごとに初期値が偽の履歴を用意する．配置先ファイルの更新と同じ優先順位で，そのメンバーの存在・由来・型・更新結果を確認する．保存元がpull_requestでforkが真である遷移に限って履歴を立てる．受信直後に削除しても履歴は残る．
- 権限は実行中に固定した入力で受信jobごとに計算し，対応する履歴と結んでから論理和を取る．別の受信jobの権限を借用しない．`--trace-lineage` と `--lineage-receipt` を併用すると，選択した対象だけが二つの式に入る．
- 受信側が管理者の固定した定義であること，許可された実行であることは入力の前提．通常のCTLでは2式と一般の配置を併せて調べられる．安全性のみでは主式1本を調べる．不達を説明するときは，そもそも外部PRの設定が可能か，対象を保存できるかも確認する．
- 配置に至る実行の存在と，その受渡しを禁止するかどうかは別の判断である．後続での読取り，実行，権限の行使は要求しない．未知処理，初期在庫，固定した前提に関する限界は[脅威モデル](../../../docs/provenance/threat-model.md)を参照．

## 回帰検査

[計画](plan.md) ・ [集計](summary.json) ・ [テスト](../../../tests/regression/member_receipts.rs)

|元の系列|合成入力|一般の配置|外部PR由来|外部PR由来かつ書込みあり|
|---|---:|---:|---:|---:|
|第79回|1,536|64|16|8|
|第88回|1,440|120|32|16|
|第89回|768|144|16|8|

第89回のみ一般の配置には兄弟ファイルも含め，後ろ2列では指定したファイルに絞った．各入力を2種類の主式で変換し，主式を切り替えてもSMV本体は一致した．CTLでは各入力で初期状態が存在し，行き止まりなし．各主式に対して安全性のみのBDD，SATともに全3,744入力で期待と一致した．入力の一部や期待値は以前の実験を再使用しており，未知のOSSに対する検出精度の評価には数えない．出力のunknown-coverageは解消していない．

## 元の記録を再現する手順

XEONの原記録は `~/tbv-v42-355564a/run/stage92/`．NuSMVと実行物のハッシュを確認して再実行する．実行物のハッシュが異なる別ビルドは旧記録の再現として扱わず，別の測定とする．

~~~sh
set -eu
A=experiments/provenance/v92
mkdir "$D"
python3 "$A/joint.py" "$B" "$D" --freeze
for arg in '' --audit; do
    python3 "$A/joint.py" "$B" "$D" --pin 3abdba36089c219219ce191128b5b59ef24258b0c4cb61ef4216c8d861eebc7a --build 7fab76c98c0ad96a4b7bd6cc794c2f7cbf25623373cd473cd46c3538ac6d5e5c $arg
done
python3 "$A/report.py" "$D"
~~~
