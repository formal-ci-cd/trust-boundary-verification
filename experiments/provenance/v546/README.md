# 送受信の一方だけに，出力の有限候補を与える

[実装前の条件](plan.md) ／ [変換器](../../../src/parser/matrix_domain.rs) ／ [NuSMVを含む回帰検査](../../../tests/regression/input_matrix_cases.rs)

送信YAMLと受信YAMLを一緒に指定したときも，既存の `--matrix-domain FILE` を片側の生成処理に適用できる．実行者が独立に把握した候補の集合を与えるための条件付き評価である．シェル本文や外部Actionから出力を推定したことにはならない．

JSONの `input_index` は，CLIに渡したWorkflowファイルの順番を0から数える．再利用専用の定義もファイル順には入るが，その定義自体には候補を付けられない．入力が複数なら番号と対象ファイルのSHA-256の両方を要求する．この番号は呼出し専用の定義を除いたrun番号と異なる場合がある．単独入力では従来どおり省略可能．

```json
{
  "input_index": 0,
  "workflow_sha256": "<先頭入力のSHA-256>",
  "job": "prepare",
  "step": "generate",
  "rows": [
    {"os":"[\"linux\"]", "kind":"[\"small\"]"},
    {"os":"[\"mac\"]", "kind":"[\"large\"]"}
  ]
}
```

各行の列を同時に出力するという仮定を置く．候補は1回の成功について1行だけ選択する．出力元の実行や後続の保存・復元はSMVの遷移で判定する．同じIDの別run，選択されなかった行，他の列との組替えによる保存を許さない．未使用の列，生成元を一意に決められない場合，入力の指紋が異なる場合は拒否する．

合成の送受信で linux-small と mac-large はそれぞれ権限差を伴う復元に到達．両方を同時に復元，linux-large，mac-small のいずれも不達．送受信で同一IDを持つ生成stepの混同を別テストで確認した．これらは既知の候補での検査であり，OSSの3組について実際の出力候補を確認できていないため，変換率の分子には加えない．

```sh
cargo test --locked --test regression matrix_domain
```
