# 第296回　Composite内部の条件を呼出しごとに束縛する

[第278回](../v278/README.md)で，1つの定義内の `steps` 参照が22種類，そのうち `if` の参照が11種類あった．個々のプロジェクトの表記に依存せず，直列Compositeに限って先行stepの観測値から後続の実行条件を構成する．既にある式の評価はSMVの遷移条件として残す．

## 根拠

[公式runnerのStepsContext](https://github.com/actions/runner/blob/main/src/Runner.Worker/StepsContext.cs#L35-L42)はCompositeの内部に個別のスコープを割り当てる．[CompositeActionHandler](https://github.com/actions/runner/blob/main/src/Runner.Worker/Handlers/CompositeActionHandler.cs#L126-L144)は各stepにその文脈を渡す．[同じ実装の条件不成立処理](https://github.com/actions/runner/blob/main/src/Runner.Worker/Handlers/CompositeActionHandler.cs#L379-L384)はスキップを記録する．[GitHubのsteps文脈](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#steps-context)では終了結果の値と失敗許容後の結論を分ける．[公式Cacheの復元処理](https://github.com/actions/cache/blob/668228422ae6a00e4ad889ee87cd7109ec5666a7/src/restoreImpl.ts)は主キーへの一致結果を出力する．ミス時の未設定値を文字列falseに置換しない．

## 対象規則と適用範囲

1. 呼出し元のIDがなく，既存の安定した呼出し条件に従う場合を扱う．内部の `if` の左辺が `steps.id.outcome`，`steps.id.conclusion`，公式Cacheの復元を伴う `steps.id.outputs.cache-hit` のいずれかで，単一の文字列定数への等号・不等号だけの条件を追加する．
2. 同じ定義の中の先行する一意なIDを，大文字小文字を区別せずに引く．先行stepの定義内位置をp，呼出し先頭の展開後の位置をbとすると，観測値は同じjobの位置b+pのものである．従来の匿名stepの内部位置名を再利用し，新たな公開IDを作らない．呼出し側に同じ位置名の干渉が疑われる場合は保留する．
3. 内部条件と呼出し条件の両方を要求する．呼出しがスキップされたとき，内部のスキップ判定だけで後続の保存を起こさない．暗黙の成功条件は既存のコンパイラで評価する．
4. `with`，`env`，シェル本文への出力代入，任意の動的添字，未解決の参照，後方のstepへの前方参照は保留する．未対応のActionや出力を既知値にしない．

## 変更前の期待

|対照|期待|
|---|---|
|同じ定義を2回呼び，先頭だけ呼出し条件が偽|最初の保存は不達，2回目は到達．両者の先行stepは別の位置|
|呼出し元にも内部と同名のIDがある|内部の実行結果は呼出し元の成否に束縛されない|
|内部の先行stepはOS条件でスキップされ，後続はskippedを要求|呼出し有効時のみ保存に到達．外側の条件が偽なら保存不達|
|実行条件の参照が公式Cacheのcache-hit|直接記述した場合とSMVが一致し，ミスでは真への比較は偽，不等号は真|
|参照元が未定義，自分自身，後続，大小文字だけ異なる重複，キャッシュ以外へのcache-hit，匿名位置名との衝突|変換拒否．不達には数えない|

この追試から実際のOSSでの対応件数の増加を推定しない．
