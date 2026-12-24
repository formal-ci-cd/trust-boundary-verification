# 第300回　非圧縮の単一ファイルの復元

[根拠と仮定](plan.md) ／ [解析](../../../src/parser.rs) ／ [型の再確認](../../../src/compiler/upload.rs) ／ [合成対照](../v302/README.md)

`actions/upload-artifact@v7` の `archive: false` で，展開後のjob 0・step 1が `note.txt` を指定する場合のシナリオの一部を示す．番号は0起算．

```json
{"upload_file_roots":[{"job":0,"step":1,"path":"/workspace/note.txt"}]}
```

通常ファイルという型だけを指定する．存在，step実行，保存成功は別に判定する．この場合，`name: ignored` を付けても候補は `note.txt` である．非ZIPのファイルが同名で返ることを仮定し，`raw-artifact-single-file` の診断を残す．

対応範囲は固定の単一相対パス，非ZIP，非上書き，通常のv8系取得に絞った．取得との組合せを入力全体で制限するため，無関係な旧版取得や合成があっても拒否し得る．型情報がないときは拡張子から推定しない．[OSS標本](../v303/README.md)にも一律に型を補わなかった．

```sh
cargo test --locked --test regression -- nonarchive_file
```
