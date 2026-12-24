# 第317回　局所変数に入ったJSONとmatrixの対応

[事前規則・追加対照](plan.md) ／ [候補の収集](../../../src/parser/matrix.rs) ／ [合成例と検査式](../../../tests/regression/input_matrix_cases.rs)

単一の生成stepが固定のJSONを局所変数に代入し，その変数を `GITHUB_OUTPUT` に渡す場合も，後続jobのmatrixを展開するようにした．以下は[公式のjob間の受渡し](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/run-job-variations#using-an-output-to-define-two-matrices)を参考にした，合成入力内の生成stepの例．ShellやActionは実行していない．

```yaml
- id: generate
  env:
    EVENT: ${{ github.event_name }}
  run: |
    PLATFORM='["linux"]'
    if [ "$EVENT" = 'push' ]; then
      FLAVOR='["small"]'
    else
      PLATFORM='["mac"]'
      FLAVOR='["large"]'
    fi
    echo "os=$PLATFORM" >> "$GITHUB_OUTPUT"
    printf 'kind=%s\n' "${FLAVOR}" >> "$GITHUB_OUTPUT"
```

## 候補と到達性

生成側が出す2つのJSON配列を，受け側の2つの軸に使う．代入のたびに以前の値を置き換え，分岐の後で両方の候補を合わせる．出力時点で変数の候補を列挙できない分岐があれば，片側の値で補完しない．展開時の候補は4通りだが，実行時の出力値との等値条件を両方とも満たすjobだけが保存できる．どの組合せが同時に成立するかはNuSMVで検査した．

|生成処理|linux-small|mac-large|linux-large|mac-small|
|---|---|---|---|---|
|各分岐からJSONを直接出力|pushのみ|pull_requestのみ|不達|不達|
|局所変数に入れてから出力|pushのみ|pull_requestのみ|不達|不達|
|生成stepをスキップ|不達|不達|不達|不達|

上段と中段では各保存が可能なことに加え，反対のイベントでその保存が成立しないことを検査した．下段は出力の未発行時に候補の保存が成立しないことだけを意味する．未発行やJSONの異常で実際のサービスが起動を拒否する振る舞いは引き続き `runtime-matrix` の診断対象である．

## 確認結果

- 変更前は3テストで変数を介した出力の候補が得られず変換拒否．変更後は関連61テストが通過し，うち4件が今回追加したもの．XEONでclippyも通過した．
- JSON objectの代入を後から置き換えた場合は，直接出力した対照と同じ2job・同じ出力条件に展開した．出力自体を上書きする別の対照では，古い値も候補にはあるが保存できたのは最後の値だけだった．
- 出力が外部生成に依存する，変数が片側の分岐にしかない，読込みで値が変わる，依存関係がない，引用が曖昧などの合成17入力では変換を拒否した．出力元の引用形式などは初回の確認後に加えた負対照である．

## 範囲と再現

既存のShell契約で構文解析でき，同一stepの通常の局所変数への単一引用の代入に限る．特殊変数，動的なJSON生成，文字列の合成，出力値がsecretとして除去される場合は保証しない．変数の他の代入まで保守的に検査するため，無関係な再代入でも拒否し得る．[第303回](../v303/README.md)で生成Shellそのものが読めなかった9件がこの変更で解消したとはいえない．

リポジトリ直下で，NuSMVをPATHに入れ，以下を実行する．

```sh
cargo test --offline --locked --test regression -- input_matrix_cases:: literal_output_cases:: restore_content_rci_probes:: matrix
cargo clippy --locked --offline --all-targets -- -D warnings
```
