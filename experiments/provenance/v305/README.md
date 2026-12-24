# 第305回　保存結果の検算と，最終版による再実行

リポジトリ直下から次の1行で[既存の集計と回答](replay.json)を検算する．実行物は `ed07974` のrelease，NuSMV 2.7.0．各評価の分母は重複するので足さない．

```sh
python3 -B experiments/provenance/v305/verify305.py
```

[検算処理](verify305.py)はこのコマンドではNuSMVを再実行しない．[公開事例](../v295/README.md)の台帳，権限差の[主対照](../v294/README.md)・[排他的な受信](../v301/README.md)・[両方が受信](../v304/README.md)，[別runへの配置](../v302/README.md)，[OSSの集計](../v299/README.md)と[残件](../v303/README.md)を照合する．未収集の入力や実サービスの挙動の検証には使えない．

## XEONでの再実行

|実行した検査|結果|
|---|---|
|[従来の1,000設定](../v282/README.md)を `ca4828f` と `ed07974` で比較|5,944回答一致．第282回の集計のうち比較後の実行物の指紋だけが変わった．反例要約の差分表も一致|
|[分岐の検査](../v283/README.md)を `5ca7d63` と `ed07974` で実施|1,512入力，5,832経路，1経路30問の174,960回答が保存済みの回答と一致．分岐機能の追加分を除く式と遷移の差も点検|
|[権限差の検査](../v294/README.md)を `ed07974` で再実行|主797・順序128・Cache75・追加31の全1,031設定，評価外や診断を含む台帳の各行が再現した|
|[保存時点の5例](../v288/README.md)，[初期集合等の16対照](../v292/README.md)，[権限差の2例](../../../examples/receipt-boundary/README.md)|全件合格．空集合と非全域での拒否を含む|
|Rust workspace|812件通過，失敗0，既存の[作成後失敗の調査1件](../../../tests/regression/upload_availability_cases.rs)はignoreのまま．fmtとclippyも通過|

上3行の再実行にはリンク先の手順で比較後の実行物を `ed07974` に替える．各手順の実行ディレクトリをPANEL，PATHS，SMALL，FULLとし，次で今回の実行記録も照合する．PANELにはcomparison.json，traces.json，その他には各results.jsonが必要．

```sh
python3 -B experiments/provenance/v305/verify305.py --compare "$PANEL" "$PATHS" "$SMALL" "$FULL"
```

引数付きの比較は，集計元の実行物・ログに依存する指紋まで一致することを要求する．[指紋](replay.json)の `summary_hashes` は上のファイル順．他のマシンやビルドでの指紋の不一致だけでは，判定が違うとはいえない．回答の比較には各評価の再集計処理を使う．
