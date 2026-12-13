# ③・④　実行前の取り決め

2026年12月13日．実装 `97f6de916db6f483f3e3f1b1cb5f8031667f293f` を変更せずに評価する．[生成器](inputs.py)，[40入力のSHA-256](inputs.json)，[期待](expected.json)と本計画を，この入力での検証器・スキャナ・ローカル再現の実行前にコミットする．不一致を見て修正・除外しない．既存の結果と実装を知る同じ研究者が設計した新規合成入力である．外部の正解集合，盲検，無作為標本ではない．

## 対象と根拠

既存4入力の読取り順序を入れ替える実験は使わない．新たに異種の保存先を中継する2構成を作り，それぞれ8条件を調べる．これらは2系列の対応のある比較で，16個の独立事例とは数えない．保存側と読取り側は別jobで，後者には [needs](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idneeds) を指定する．マーカーは公開の固定文字列とLFだけである．

- ac は PR run で作ったArtifactを次のworkflow_runで取得し，別のjobにCacheで渡す．PR生成過程を未信頼とする研究上の定義を適用．初期Cacheなし，Cacheの書込み許可を明示．
- ca は push で，未信頼と指定したCache在庫一件を復元してからArtifactにして別jobへ渡す．在庫の存在や由来をYAMLから推定しない．
- 実行条件はシナリオで固定．単一の対象パス，保存名，供給元，利用siteを選ぶ．新規workspace，外部競合なし，起動・認証・操作可能時のサービス成功，同一scopeを仮定．Cache versionは保存と復元の等価関係を照会で固定．splitのみ異なる．[Cacheの検索条件](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching)，[保存](https://github.com/actions/cache/blob/55cc8345863c7cc4c66a329aec7e433d2d1c52a9/src/saveImpl.ts)，[復元](https://github.com/actions/cache/blob/55cc8345863c7cc4c66a329aec7e433d2d1c52a9/src/restoreImpl.ts)と[②で確認した単一ファイルのArtifact契約](../../../docs/validity.md)を根拠とする．

## 先に固定する判定

期待の9桁は左から，①供給物あり・中継開始，②中継先に初回復元，③再保存直前に対象あり，④その時点で未信頼の共有物由来，⑤第二の保存物あり，⑥最終jobに復元，⑦対象内容を読む，⑧その読取りが未信頼の共有物由来，⑨さらに実効writeあり．対象内容は常に同じ．④は③に付随する由来条件であり，⑤〜⑦は④の真を要求しない．

|条件|passとの違い|予測する最初の差と理由|
|---|---|---|
|pass，sibling|そのまま中継，または別ファイルだけ生成|両方成立．対象は変更されない|
|rebuild|中継時に対象に同じ値を再生成|④．現在の生成元が変わり，保存・復元・読取りは可能でも⑧⑨は消える|
|disabled，divert|再保存をskip，または別名を要求|それぞれ⑤，⑥．取得失敗時のjob完了は要件にしない|
|unread，readonly|読むstepをskip，または最終jobがreadのみ|それぞれ⑦，⑨．復元までは成立|
|split|passと全く同じYAML・シナリオでCache versionのみ不一致|acは⑥，caは②．名前やkeyだけでは復元できない|

NuSMV 2.7.0で各段階の存在と，肯定経路の同一実行での連結を確認する．遮断には直前までの到達，passでの成立，対象命題の不達を要求．仮定を満たす初期状態なし，式の欠落，型エラー，遷移全域性未確認，必要な情報の未表現，検査失敗，時間超過は未決．想定外の結果は不一致として別記．有限モデルの不達を実環境へ一般化しない．

## 比較と実行記録

1. 14組の異なるYAMLを同一バイトでCodeQL 2.27.6 Actions 0.6.41既定・security-and-quality，zizmor 1.33.1 regularに渡す．splitには同一YAMLの結果を再利用．シナリオ・version条件は形式検証だけに渡す．全警告の規則と位置，単一の指摘が再保存と最終読取りの両位置を含むか，passとの変化を比較．位置の併記だけでは実行可能性や遮断理由の証明と扱わない．
2. ローカルの独立した一時領域でzip・tarを作成し，別workspaceへ内容を移して読取りバイトと途中の書込みを記録する．YAMLのコマンド，実Action，外部workflowは起動しない．名前・versionの選択，skip，初期在庫は設定した条件であり，GitHubの挙動，権限，信頼性を測ったとは言わない．
3. 既知のTanStackの対策前後について，固定入力での既存の比較結果と仮定を外した感度を区別する．新規入力の分母に含めない．いずれも既存手法に対する検出精度の優位性を評価しない．
