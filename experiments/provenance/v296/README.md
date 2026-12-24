# 第296回　直列Compositeの内部で先行stepの状態を参照する

**同じCompositeを複数回呼んでも，各呼出しの中で実行したstepの結果を，その呼出しの後続条件から参照できる．** 内部ID自体は呼出し側に公開しない．[事前の期待と仕様根拠](plan.md) ／ [追加対照](controls.md) ／ [変換](../../../src/parser/composite.rs) ／ [小規模な回帰試験](../../../tests/regression/composite.rs)

## どう変換するか

例えば，内部の `emit` が成功したときだけ保存する条件を考える．

```yaml
- id: emit
  shell: bash
  run: echo ready > result.txt
- if: steps.emit.outcome == 'success'
  uses: actions/upload-artifact@v4
  with: {name: bundle, path: result.txt}
```

外側のjobに既に1stepがあり，その後にこの2stepを2回展開する場合，先行stepの番号は0始まりで1と3になる．それぞれの後続は同じjobの1と3の結果を見る．前の呼出しがスキップされても，後の呼出しがスキップされたという意味にはならない．

先行IDの定義時の相対位置を記録し，呼出し位置を加え，コンパイラの既存の匿名位置名に変換する．matrixでjobが複製された場合も，step番号に加えて評価中のjob番号で状態変数を選ぶ．呼出し条件と内部条件を両方要求し，[暗黙の成功条件](https://docs.github.com/en/actions/reference/workflows-and-actions/expressions#status-check-functions)を既存の変換規則に残す．例えば `outcome == 'failure'` を書くだけでは，失敗後の実行を有効にはしない．

## 境界

- 内部の `if` のみ．左辺は先行stepの `outcome`，`conclusion` または公式Cacheの `outputs.cache-hit`，右辺はそれぞれ状態名または `'true'`，`'false'`，`''`．比較は `==` と `!=`．出力値は同じ直接記述に用いるモデルの状態から得る．
- 前方参照，未定義ID，内部で重複するID，添字参照，呼出し側のID・参照と展開位置の干渉などは拒否する．照合は保守的なので文字列中の参照らしい記述でも拒否し得る．
- `run` 本文や `with`・`env` への出力の代入，呼出し元への出力公開，任意の論理式，入れ子は今回の拡張に含めない．未対応Actionの結果は従来の診断の対象になる．

## 再現

NuSMVをPATHに置いてリポジトリ直下で実行する．

```sh
cargo test --locked --test regression -- composite::
```

検査は合成YAMLのみに対して行う．外部Actionを実行しない．[第278回](../v278/README.md)の `if` に参照があった11定義全てへの対応を意味しない．

XEONでの初回実装 `edb84a0` と追加対照 `9e08fc4` の検査では，他の境界関連テストを含む組でそれぞれ17/17件，20/20件が通った．このうち今回追加したCompositeのテストは最終的に7件である．その後，匿名位置名の干渉判定を先行元だけでなく当該jobの展開された内部位置全体に広げた．呼出し側が内部の後続位置や末尾を直接参照する2つの負対照は，この20件の時点の試行には含まない．

[最終版のworkspace検査](../v305/README.md)では，追加した2つの負対照も含めて合格した．[固定標本](../v299/README.md)では，Composite原本を指定して展開できる件数は18件のままだった．
