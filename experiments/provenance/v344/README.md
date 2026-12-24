# 第344回　job内の非同期保存を直列として検査してしまう例

[公式のstep構文](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idstepsbackground)では，backgroundを指定したrunやusesの完了を待たずに次のstepへ進める．parallelはグループ内で並行に実行し，全ての完了を待つ．出力の公開と失敗の反映に待合せが関係する．公式資料の仕様と，個々のrunnerへの配備状況，実際の実行結果は区別する．

## 最初の対応

[第331回の版](before.json)では，異なるファイルを同名で保存する2つのstepのうち最初の1つにbackgroundを付けても，付けない場合とSMVがバイト一致した．未対応を示すstep-key診断が付くが，式を検査すると1つ目だけが復元可能になる．先に保存できた世代を残すという仮定でも，2つ目が先に完了する経路を根拠なく除いてしまう．[小型の実行順モデル](../v345/README.md)も参照．

[初期の修正4a2f61c](after.json)では，再利用workflow展開後とComposite展開前の間で，逐次として解釈できない指定を検出する．通常の逐次stepにある文字列・環境変数を誤って除外しない．Booleanのfalseは背景化しないことが分かるので，そこだけ既存の逐次処理を利用する．

|合成対照|件数|修正前|修正直後|
|---|---:|---|---|
|通常，false，文字列，env，idなし同期Composite|5|逐次として変換|同じSMVと受信回答．falseのstep-key診断のみ削除|
|送信側のbackground，動的指定，受信側のbackground|3|未対応診断を付けて逐次として変換|非同期処理の未対応を明示して拒否|
|待合せ，取消し，並行群，非同期Composite等|11|一般構文エラーかComposite制約で拒否|非同期処理の位置とキーを明示して拒否|
|id付き同期Composite|1|既存の呼出し制約で拒否|同じ拒否|

合成20設定のうち同期として処理した5件では，各世代の取得をNuSMVで確認した．初回の18件にある誤った期待の扱いは[計画への追記](plan.md)のとおり．実験のdynamicは動的Booleanを確定できない場合の拒否対照で，その指定がサービスに受理されることを主張しない．

## 再現

```sh
p=experiments/provenance/v344/observe344.py
python3 -B "$p"
python3 -B "$p" old "$BEFORE" before
python3 -B "$p" old "$BEFORE" before --audit
python3 -B "$p" revised "$AFTER" after
python3 -B "$p" revised "$AFTER" after --audit
```

BEFOREは0811e22，AFTERは4a2f61cの実行物．oldとrevisedは未作成の作業先．後続の版で対応を拡大した場合もこの初期の記録は残す．
