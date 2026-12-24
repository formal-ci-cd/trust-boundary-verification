# 書込み可能なjobに届くことと，権限差のある経路を区別する

```sh
cargo build --release --locked
python3 -B examples/receipt-boundary/show.py
```

NuSMV 2.7.0とPython 3.12を使用した．リポジトリ直下で実行する．2つのYAMLをSMVに変換して検査し，ログを新しい `outputs/receipt-boundary-*` に出力する．WorkflowやActionは起動しない．

|送信job Bのcontents|外部PR|対象保存|復元|書込み側の復元|権限差を伴う復元|
|---|---|---|---|---|---|
|[write](sender-write.yml)|可|可|可|可|不可|
|[read](sender-read.yml)|可|可|可|可|可|

## なぜこうなるのか

Aは読取り，Bは上表の権限で，同名の報告を上書きなしで保存する．Bだけ失敗を許容する．受信側は生成runの成功時に読取りのread0，失敗時に書込みのread1が受信する．

- Aが先着すると，Bの保存は衝突で失敗するが，Bは失敗を許容する．生成runは成功し，read0にAが届く．
- Bが先着すると，Aの保存が失敗する．生成runは失敗し，read1にBが届く．

Bがwriteの例ではA→read0，B→read1の両方で権限差がない．BをreadにするとB→read1だけが今回の標準ポリシーに違反する．送信側の権限を下げても，届き得る世代の組合せは変わらない．これは**権限差を識別する合成対照**である．送信側への権限付与を対策として勧めるものではない．

[シナリオ](settings.json)は権限差の有無を比べるため，privateリポジトリでforkへの書込みトークン送付が許される場合を仮定した．初期Cacheは空，通常操作は成功，候補選択は必須，外部取消しなし．公開forkで送信側の書込みが制限される場合は，Bの宣言がwriteでも実効権限を判定する．

[1,536設定の比較](../../experiments/provenance/v301/README.md) ／ [正式な判定条件](../../docs/provenance/boundary-policy.md)
