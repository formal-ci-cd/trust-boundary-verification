# コンテナ内で変換・検証する

リポジトリのルートから実行する．`/repo`はソースの読取り専用領域，`/out`はホストの`outputs/rust`に対応する書込み領域である．

## 起動とコンテナへの入り方

```sh
mkdir -p outputs/rust
docker compose build model
docker compose up -d model
docker compose exec model bash
```

コンテナ内では次のように実行する．

```sh
workflow-smv compile examples/producer.yml examples/consumer.yml --output /out/demo-002/model.smv
workflow-smv verify /out/demo-002/model.smv --log /out/demo-002/check.log --timeout 300
exit
```

コンテナに入らずに実行する場合は，各コマンドの前に`docker compose exec model`を付ける．常駐させずに実行する場合は`docker compose run --rm model workflow-smv ...`を使う．

## 条件JSON

```json
{
  "repository_default_write": false,
  "send_write_tokens": false,
  "operation_outcome": true,
  "cache_policy": "github-current-2026-11-14",
  "runs": [
    {"run": "run0", "event": "pull_request", "fork": false},
    {"run": "run1", "workflow_present": true}
  ]
}
```

`--scenario conditions.json`で渡す．runは入力順の`run0`，`run1`，または一意のworkflow名で指定する．CLIは`--run`で指定した1つのrunに適用し，複数runの制限はJSONへ記述する．同じrunへのJSONとCLIの重複はエラーにする．旧Python版のscenario JSONをそのまま渡すことはできない．

## 開発・テスト

```sh
docker compose build dev
docker compose run --rm --no-deps dev python3 experiments/evaluate.py controls
docker compose run --rm dev cargo fmt --all -- --check
docker compose run --rm dev cargo clippy --locked --offline --all-targets -- -D warnings
```

開発コンテナではソースを書き換えられる．実行用コンテナではソースを読取り専用にし，ネットワークと追加権限を無効にする．Dockerイメージの構築時に限り，Rustの依存を取得する．依存版は`Cargo.lock`に固定する．

## 出力と終了

- `.smv`：NuSMVへ入力する有限状態モデル．
- `.smv.map.json`：IR，外部条件のdomain・記号，変数，property，診断と仮定．
- `check.log`：実行コマンド，NuSMVの出力，反例，終了コード，秒数，propertyの真偽．

既存出力は上書きしない．次の実行では`demo-003`などの新しいdirectoryを使う．`outputs/`はGit管理外であり，再生成できる出力を削除してもソースは失われない．実験の証拠として残したいlogは別に保存する．

```sh
docker compose down
```

## 条件比較と反例

```sh
workflow-smv verify /out/demo-002/model.smv --condition run0.fork --log /out/demo-002/fork.log --timeout 300
```

300秒の上限は各側に適用する．両側のコマンド・出力・反例・要約は1つのlogへ集め，追加の制限モデルは一時領域で処理する．元のSMVは変更しない．`observed_conditions`は反例中の値，`necessary_value`は両側の比較で確認できた場合だけ付く値である．

初期状態が空なら`empty-initial-domain`，遷移が全域でなければ`non-total-model`，検査が終わらなければ`timeout`として通常の不達から分離する．

Cacheの政策版は`--cache-policy github-current-2026-11-14`または`--cache-policy github-historical-2025`で選ぶ．省略時は前者を使う．履歴版にcache-modeを組み合わせた入力は拒否する．
