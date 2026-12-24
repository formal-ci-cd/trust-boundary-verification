# 第352回　matrixの型を残してjobの失敗許容を決める

[事前規則](plan.md)と[合成対照](panel352.py)は `e6471c9` で固定した．OSSの個別入力は使用していない．

| [照合結果](results.json) | 修正前 `51aeb0e` | 修正後 |
|---|---:|---:|
| 変換し，全行の許容値が期待と一致 | 1/15入力 | 15/15入力 |
| 上記の行数 | 2/54行 | 54/54行 |
| 指定診断を伴う拒否が期待と一致 | 14/14入力 | 14/14入力 |

各列は展開順の文字列で `1` が許容，`0` が非許容，JSONの `null` は入力全体の `unsupported-job-failure-policy`．修正後の54行は許容28，非許容26．修正前の14入力は行ごとの真偽を得る前に拒否された．この表が測るのは変換とIRの値であり，実標本の回復数，信頼境界違反数，GitHub上の再現率は測っていない．

## モデル検査での確認

[恒久テスト](../../../tests/regression/job_result.rs)の `tolerated_matrix_failure_preserves_raw_failure_and_changes_the_next_run` は，送信側でpreviewだけが失敗する2行のmatrixを使う．`fail-fast: false`，取消しなし，操作成功固定のもと，存在しないファイルの保存を `if-no-files-found: error` とする．受信側は送信runの成功時だけ進める．送信側の2行がそれぞれfailed，doneにいることを各照会で同時に要求した．

| 失敗を許容する行 | 受信側doneに到達 | 受信側skippedに到達 |
|---|---|---|
| preview | 可 | 不可 |
| stable | 不可 | 可 |

4照会とも初期状態あり，NuSMVの終了成功と回答1件を検査した．許容されても送信側の生の失敗は残る．このテストは受信側のjob起動条件を扱う．成果物の復元を確認する照会は含まない．

## 追加の互換性検査

29件の照合後に，固定添字を使った直接参照 `${{ matrix.x[0] }}` の退行を発見した．軸 `[[true,false],[false,true]]` で修正前は `10`，初版は拒否．既存展開器が扱う末尾の定数添字を許可し，型の差が付く文字列の列，範囲外，負数，動的添字も恒久テストに加えた．29件には後付けで合算していない．再測定のJSONは初版とバイト一致した．

[評価器](../../../src/parser/job_policy.rs)は元の式を直接読み，式の途中でmatrix値をソースへ挿入しない．既存の直接参照で文字列の `true` と `false` を受け付ける挙動は互換性のため残した．論理演算が返した文字列をそのように扱う範囲には広げていない．式の再帰は32段未満に制限している．動的なcontext，欠損キー，配列検索，非ASCIIの大小比較等は未対応．

## 再現

Rust，NuSMV，Python 3を含む開発環境で行う．同じ環境で `51aeb0e` のCLIを別名で用意し，`BEFORE` に指定する．

```sh
cargo fmt --all -- --check
cargo test --offline --locked --test regression job_result:: -- --test-threads=2
cargo test --offline --locked --lib expansion:: -- --test-threads=2
cargo clippy --offline --locked --all-targets -- -D warnings
cargo build --offline --locked --bin workflow-smv
python3 experiments/provenance/v352/panel352.py "$BEFORE" "${CARGO_TARGET_DIR:-target}/debug/workflow-smv" | cmp - experiments/provenance/v352/results.json
```

XEONのネットワーク無効の開発コンテナでjob_result 9件，expansion 10件が通過し，fmtとclippyに指摘なし．比較に使ったdebug実行物のSHA-256は修正前 `8a6f044abe367220ea25c02034cb111f96bad373b20d239ca15db84b37b48b0e`，修正後 `620fa092fb6e7bc8dae0cf64ebc1a7e07ebfe2575ed3c493afa67c04f8d4b779`．実workflowは起動していない．
