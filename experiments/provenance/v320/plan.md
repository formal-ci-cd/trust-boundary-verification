# 第320回　復元が決まっても，権限差を伴う復元が決まるとは限らない

[第312回の計画](../v312/plan.md)に従う独立の事前期待．担当者は過去の議論を知っているが，対象の実装・SMV・検査結果を使わず，[入力と計算手順](panel320.py)を固定した．YAMLの実行は行わない．外部の人手による盲検評価には当たらない．

## 1．入力と仮定

- 生成側は外部forkのPR．送信jobは2つで，各jobで中身の異なる無害なテキストを用意し，公式upload-artifact v4で同名の成果物として1回ずつ保存する．保存順は並列，左が先，右が先の3通り．実行の順を列挙する．
- [公式の上書き](https://github.com/actions/upload-artifact/blob/v4/README.md#overwriting-an-artifact)では置換に成功すると新しい世代だけが残る．先着は常に成功．同名の後着は上書きなしなら失敗し先着だけが残る．後着の失敗を [continue-on-error](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idstepscontinue-on-error) で許せば生成runは成功，許さなければ失敗とする．削除と作成は1遷移として扱う．
- [workflow_runの成否](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#running-a-workflow-based-on-the-conclusion-of-another-workflow)で受信jobを切り替える．生成側が成功ならonpass，失敗ならonfail．両方が明示的なactions読取り権限を持ち，起動元のrun IDで同じ名前を指定する．どちらか一方だけが実行し，復元は成功する．
- [権限の調整](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#how-permissions-are-calculated-for-a-workflow-job)はprivateで許可されたPRとして扱う．生成側2jobのcontents書込みを各々許すかどうかの4通りに，両方が書込みを要求してもforkの制限で両方とも読取りになる対照を加える．受信2jobでは独立に4通り．
- 取消しなし，候補選択必須，競合以外の操作成功，初期Cacheなし．idleは各未終了状態で可能，公平性なし．少なくとも一つの終了先が各状態から残る．

## 2．観測点と3仮説

Cは指定対象をいずれかの送信jobが保存していて受信側が待機している状態，Dはさらに生成側全jobが終了した状態．初期状態ではどちらも偽．先着の保存で初めてCに入る．上書きでも先着から後着へ一括で切り替わるためCから出ない．生成側が終了し，受信側が動き始める直前にDに入る．各観測点での停留と途中状態は，そこから到達可能な結果の集合を変えない限り同じ分類にまとめてよい．

1. **optional**　後着が上書きを指定したとき，先着を削除する前に失敗して旧世代を残すか，置換に成功するかを後着の保存時に選ぶ．
2. **success**　上書きを指定したときは置換成功だけを許す．上書き指定がなければ衝突による失敗を維持する．設定に `assume_overwrite_delete=true` を加える．
3. **preselected**　optionalと同じ終了結果を許すが，上書き時の成否が初期状態ですでに確定している仮説．検査で設定を追加するものではなく，分岐が生じる時点だけを変えた別の比較用の予測である．

いずれもサービスの競合時の詳細を実測したものではない．削除完了から作成までに観測可能な隙間がある場合や，削除後の作成失敗がある場合は対象外．

## 3．判定

Yは両run終了かつ対象の履歴があること，Zは終了かつその履歴がないこと．履歴は，単純復元 `receipt` と，その世代の保存元にないcontents書込み権限を実際の受信jobが持つ復元 `boundary` の2種類．両方を同じ有限履歴上で調べる．

`panel320.data()` は設定ID，入力3ファイルのbytesの辞書，登録行の順に返す．入力のSHA-256は `row["hashes"]` に格納した．successのシナリオは `panel320.encode` で直列化したときの指紋を `row["success_config"]` に格納する．各回答は `row[仮説][履歴]["C"または"D"]` から読む．

|キー|検査すること|
|---|---|
|seen|観測点に到達可能|
|any|任意時点で，〔Yのみ，Zのみ，両方，終了不能〕の各状態がそれぞれ存在するか|
|entry|観測点に入った直後について同じ4問|
|trap，stall|その後終了不能になる状態への到達，その後一度も終了せず続ける実行の存在|
|all_y|観測点があり，全ての到達可能な観測点で終了可能かつYにしか終了しない．全経路の終了は要求しない|

全ての問いで初期集合からの存在到達を使う．各4問の真の件数は重複する．各モデルで初期集合の非空性と全域性を確認し，検査失敗・未表現を陰性に加えない．

## 4．事前登録

`python3 -B experiments/provenance/v320/panel320.py` で生成する全行のSHA-256は `d7a9cb5622eb5fc415bd54ec7f9b2e1653b8127d0654c0aa0c68e550e301dc57`．上書き4 × 失敗許容4 × 順序3 × 送信権限とfork条件5 × 受信権限4 = 960設定，異なるYAML対は768．

単純復元はどの仮説でも全960設定で終了するなら必須．権限差付き復元の予測を示す．

|仮説|C進入時にYのみが存在|C任意でYのみが存在|同じCから両方|全Cで終了するならYが必須|
|---|---:|---:|---:|---:|
|optional|246|398|176|186|
|success|320|320|0|256|
|preselected|398|398|0|186|

optionalのうち152設定では，初回のC進入時はYのみに決まる状態がなく，それ以後のCで初めてYのみに決まる状態が生じる．全ての実行でYが必須になるという意味には取らない．Dではどの仮説でも既に成否と受信先が確定し，同じ状態から両方に進める設定は0と予測する．
