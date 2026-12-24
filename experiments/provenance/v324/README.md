# 第324回　同じ保存状態から，復元ありの2通りの終了へ

**同じArtifact名を受信した2経路で，最初の保存直後から上書き直前まで全92変数が同じだった．一方では権限差のある復元が起き，もう一方では起きなかった．** [第320回の説明例](../v320/README.md) `left-010000110` の入力を使った．[第322回](../v322/README.md)の結果を見てから選んだ1例で，評価用の入力件数には加えない．

[事前の確認条件](plan.md) ／ [2経路の全状態と入力](results.json) ／ [異なった変数とその値](difference.json) ／ [削除結果を固定する対照](arms.json)

## 1．2本の実行

外部PRの生成側で，読取りのみのhazelが保存し，読取りのみのwillowが同名で上書きを試みる．生成runが成功すれば書込み可能なonpass，失敗すれば読取りのみのonfailが復元する．操作そのものの成功を設定し，取消しなし，対象選択を要求する．同名衝突と削除の成否は別にモデル化してある．

入力Uᵢで状態SᵢからSᵢ₊₁へ移る．番号は0起算で，NuSMVのXMLの最初の状態idは1．各欄の差は同じ時点での経路間の差を数えた．

|遷移先|処理|旧物保持 keep|上書き replace|異なる状態変数|
|---|---|---|---|---:|
|S0|初期|4jobとも待機|同左|0|
|S1，S2|hazel開始・ファイル用意|保存前|同左|各0|
|S3|hazelのstep 1で保存|object_0が存在．Cに進入|同左|0|
|S4，S5|willow開始・ファイル用意|上書き直前|同左|各0|
|S6|willowのstep 1で上書きを試行|失敗．object_0が残る|成功．object_1に交代|9|
|S7|onpassの条件判定|スキップ|step 0へ|10|
|S8|onfailの条件判定|step 0へ|スキップ|11|
|S9|動作する受信jobのstep 0で取得|hazel → onfail|willow → onpass|28|

S0〜S5の各時点でVAR 67個とFROZENVAR 25個を**値そのもの**で照合した．入力は各遷移6個でU0〜U4も一致した．この設定の取得先は両方とも `/workspace/inbox` である．同じ名前と取得先でも届いた世代は違う．

## 2．最初に違った値

- U5で `artifact_delete_j1_s1` だけが偽と真に分かれた．S6で異なった変数は，willowの `pc_j1`，`had_failure_j1`，`outcome_j1_s1`，`conclusion_j1_s1` の4個，世代の存在 `object_0`，`object_1` の2個，object_1の未信頼フラグ，そのreport.txtの存在と未信頼の2個の計9個．
- U6，U7はそれぞれ同じ受信jobを選んだ．U8だけは動作するjobが異なるため，`actor` が3と4に分かれた．選択値 `choice_j2_s0=1`，`choice_j3_s0=2` は両方とも同じ．スキップした側の選択値は取得を発生させない．**全9遷移で違った入力は2箇所**である．
- S9では `object_receipt_0_pr_restored` と `object_receipt_3_pr_restored` のどちらが立つかが違った．観測した7個のDEFINEのうち，`pr_object_restored` は両方で真．`pr_artifact_boundary` は旧物保持で偽，上書きで真．`boundary_outcome_no` と `boundary_outcome_yes` も反転した．DEFINEは状態変数の個数に含めない．

[差分表](difference.json)はセルごとに左がkeep，右がreplace．存在しなくなったobject_0の由来ビット自体は上書き後も真のまま残る．この値だけから復元した世代を判断していない．

## 3．削除の成否をいつ決めるか

第322回と同じ3仮説で各42問のCTL回答，照会ファイル，NuSMVログの指紋が一致した．既定のモデル本体には変更を加えなかった．追加2仮説は登録済みの別条件である．

|仮説|再生した経路|最初の保存直後の比較|同じ進入状態から違反あり・なしに進めるか|
|---|---|---|---|
|optional　削除時に決定|keep，replace|S3の92変数全て一致|可|
|preselected　初期状態で選択|keep，replace|93変数中，削除の成否1個だけがS0から異なる|不可|
|success　削除は成功に限定|replace|旧物保持の経路を例示していない|不可．この設定では終了時の違反ありだけが可能|

preselectedでは実験用コピーの削除成否をIVARからFROZENVARへ移し，2つの値に固定した．successでは第320回のsuccess_configを使い，生成SMVが `TRANS artifact_delete_j1_s1` の1行だけ異なることを照合した．両対照とも削除変数の扱い以外の状態と入力を既定の例から変えずに再生した．同じ状態から両方へ到達できないことと，終了すれば復元されることはCTLに基づく．具体的な2本の再生が示すのはその経路の存在に限る．

## 4．確認方法

[既定の2経路](replay324.py)では[第196回の補完手順](../v196/replay196.py)で，非縮約モデル上で `execute_partial_traces -e sat` と `execute_traces -e sat` の両方を実施した．旧物保持の経路を先に補完し，S0〜S5を後者にも固定した．[全変数照合](../v196/paths196.py)ではNuSMVが省略した単一値の列挙型だけをその唯一の値で埋める．受信jobの内部順は入力の記載順とは異なる．job IDで役割を確認した．[残り2仮説の再生](arms324.py)は最後の状態のpc_j2だけを未指定にして補完・実行し，その値も予測と照合した．

```sh
p=experiments/provenance/v324
python3 -B "$p/check324.py"
```

保存結果の検算では状態，入力，判定の値をそれぞれ1個変え，全て拒否されることを確かめる．再実行にはLinux上のPython 3.12，変換器c7f600fとNuSMV 2.7.0の同じ実行物を使用する．Bは変換器，NEWは未作成のディレクトリ．

```sh
set -eu
for mode in '' --audit; do
  python3 -B "$p/replay324.py" "$NEW" "$B" $mode
  python3 -B "$p/arms324.py" "$NEW" "$B" $mode
done
cmp "$NEW/results.json" "$p/results.json"
cmp "$NEW/arms.json" "$p/arms.json"
```

実際のWorkflow・Actionを実行していない．実サービスの削除失敗率，実行順の頻度，復元後の実行や侵害は測っていない．
