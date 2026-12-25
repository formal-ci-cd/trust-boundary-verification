# needsを1行変えると，モデル検査のどの答えが変わるか

**4つとも，書込み権限がある受信側でreportを復元する実行がある．** ただし，どの時点でその結果が決まるか，どのjobの失敗と同時に起こるかは異なる．

## 実行

NuSMV 2.7.0をPATHに置き，リポジトリ直下から実行する．出力先は存在しない名前にする．YAMLは変換器への入力であり，workflow・Action・記載されたrunコマンドは実行しない．

```sh
cargo build --release --locked --offline
python3 -B examples/receipt-dependencies/run.py target/release/workflow-smv outputs/needs-demo-01
```

## 何を変えたか

送信側のpreAとpreB，postAとpostBはそれぞれ同名のメモを保存する．先着だけが成功すると仮定する．publishが別名のreportを保存する．[受信側](reader.yml)は共通で，送信成功時には読取り側，失敗時には書込み側が復元する．[設定](settings.json)で外部forkのPRを固定し，取消しや通常操作の偶発的な失敗を除いた．

### 1．同じ保存直後の状態から両方に進めるか

[free.yml](free.yml)から[wait-first.yml](wait-first.yml)へ変更．この組はpreBの失敗だけを許容しない．

```diff
   publish:
+    needs: [preA]
     runs-on: ubuntu-latest
```

変更前はreportを先に保存できる．その直後からpreBが先着すれば読取り側，preAが先着すれば書込み側へ進む．変更後はreportを保存した時点で，preAとpreBの先着は決まっている．[全変数で終了時の状態を比べた結果](../../experiments/provenance/v391/README.md)では120状態が一致した．

### 2．待ち先が成功せずにpublishだけ成功できるか

[one.yml](one.yml)から[two.yml](two.yml)へ変更．この組では後着の失敗を許容しない．

```diff
   publish:
-    needs: [preA]
+    needs: [preA, postA]
```

変更前は，preAとpostBが先着すると，publishは成功でき，postAは失敗する．変更後はpostAが失敗するとpublishもスキップされる．publishの成功，postAの非成功はそれぞれ可能だが，同時には成立しない．[第399回](../../experiments/provenance/v399/README.md)では同じ違いを39対で調べた．

## 読み方

|例|権限差のある復元|保存直後からの分岐|公開成功|postA非成功|最後の2条件が同時に成立|
|---|---|---|---|---|---|
|free|あり|あり|あり|なし|なし|
|wait-first|あり|なし|あり|なし|なし|
|one|あり|なし|あり|あり|あり|
|two|あり|なし|あり|あり|なし|

[実行スクリプト](run.py)は通常の検査で最初の2問を確認する．次に，生成した状態遷移を別ファイルにそのまま残し，観測用の定義と3問を追加して検査する．Eを両runの終了とすると最後の問いは `EF (E & pc_publish = done & pc_postA != done)`．通常の検査と同様に否定した安全性の式で調べる．実際のPC番号は対応表から取得する．

ログの `cache-inventory-closed` は初期Cache在庫の仮定を明示した診断．結果はこの有限モデルのもので，実行された回数，復元後の利用，実際の被害は示していない．
