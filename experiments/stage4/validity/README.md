# RQ1　有限の成功経路と中間状態の照合

[結論の適用範囲](../../../docs/validity.md)・[検査方針](plan.md)・[実装](validate.py)・[検査結果](results.json)

**既知入力による規則検査**．元の4入力は開発時にも使用した．参照手順は人手で書き，生成したSMVと旧期待JSONから導出していない．検査項目の具体化や補助対照は実装を見て行った．未使用入力の正解率や独立した実機検証には数えない．

## 再現

リポジトリのルートで実行する．Python 3.10以上，Rust，Cargo.lockの依存キャッシュ，PATH上のNuSMV 2.7.0を使用．WorkflowやActionのコードを実行しない．一度に起動するNuSMVは1本．手元でビルド約8秒，検査約6秒．

```sh
set -eu
p=experiments/stage4/validity
d=$(mktemp -d)
git archive fe524084a12d1610912352b70452118f1fcee692 Cargo.toml Cargo.lock src assets | tar xf - -C "$d"
(cd "$d" && CARGO_TARGET_DIR="$d/target" cargo build --offline --locked)
python3 -B "$p/validate.py" "$d/target/debug/workflow-smv" "$d/check"
cmp "$d/check/results.json" "$p/results.json"
printf '%s\n' "$d/check"
```

出力先は新規ディレクトリに限定．[元のYAMLとシナリオ](inputs.sha256)はSHA-256で照合する．変種のYAML，参照状態列，SMV，対応表，照会，実行ログ，回答は出力先の条件別ディレクトリに残る．`results.json` の `model` と `queries` はSMVと照会・期待JSONのSHA-256．比較時は式・モデルの変更も差になる．

## 数え方

|集合|対象|照会数|結果|
|---|---|---:|---|
|`projections`|媒体2 × 順序2 × 権限2 × 値の同異2|184|16条件で一続きの経路あり．112段階で投影の矛盾0|
|`boundaries`|未知の読取り2条件と保存パス4条件|34|事後に観測を固定．未対応パスでは保存候補0|
|`negative_controls`|読取りが先のwriteあり・同値上書きで参照だけを変更|22|両媒体で `diff_restore` と `one_trace` が期待から外れた．最終的な利用判定は維持|

[照会処理](../historical/probes.py)は各式 Q に対し `AG !(Q)` を検査する．[復号処理](../run.py)が真偽を反転し，JSONの `true` は **Q が到達可能** を表す．初期状態の例，遷移の全域性，マーカー，診断，回答件数，終了状態が揃わなければ中断する．無効な式やタイムアウトを不達にしない．

1. 段階 i の位置と完了済みstepの成功・取消なしを Gᵢ，参照状態に一致する条件を Pᵢ とする．Pᵢ はファイル・保存物の存在，存在時の内容，未信頼性，共有物由来，転送，読取り履歴等のうち対象に適用する項目を含む．Cacheは初期在庫の維持，完全一致と新規保存なしも調べる．
2. `one_trace` は `(G₀ ∧ P₀) ∧ EX ((G₁ ∧ P₁) ∧ EX (…))`．全jobがwaitingの位置から終端まで一つの実行を要求する．`EX` は直後の状態が一つ以上あることを表す．別の実行から段階を寄せ集めることはできない．
3. 各 `diff_*` は `Gᵢ ∧ ¬Pᵢ`．当該段階までに成功していれば，後で失敗する経路も対象．全段階が実際に通れることは手順2で確認する．
4. 読取り内容・未信頼利用・特権利用を別に16×3式，値を変更した8条件では逆の内容の読取りも8式照会する．112＋16＋48＋8＝184．全成功を要求しない単独の到達性もここで調べる．
5. 補助対照の `differences: []` は観測を再現したという意味．動的パスを正しく扱えたという意味はない．負対照では意図した2種類の差が出なければ検査を失敗させる．

## 版と追加点検

`32d5b8b` で動的パスを調べる途中，`echo "ITEM=packages/entry.txt" >> "$GITHUB_ENV"` の値を変数の有限値域に含めず，NuSMVが代入を拒否した．この失敗は未決．`fe52408` は変数展開を含まない二重引用符付きの固定値を収集する．[回帰テスト](../../../tests/regression/literal_output_cases.rs#L3)は同じ値が後続の比較式に現れなくても，次stepに進んで環境変数と出力に値が残ることを確認する．16条件の主検査は修正前後でモデル・照会のハッシュと回答が一致．補助対照は修正後の値．

固定版の保存済みソースがある場合は `python3 -B experiments/stage4/validity/check_sources.py outputs/action-contract-review-2026-12-02/sources` で登録表のハッシュと照合できる．対象はupload 15，download 5，Cache 13ファイル．ソース原本はこの検査パッケージに同梱しない．上のモデル検査は原本なしで再現できる．
