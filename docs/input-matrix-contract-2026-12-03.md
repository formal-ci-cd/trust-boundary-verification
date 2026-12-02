# Boolean入力によるJSON matrix選択

`fromJSON(inputs.flag && 'JSON-A' || 'JSON-B')`のように，Boolean入力から有限のJSONを選ぶmatrixへ対応しました．入力の既定値だけに固定せず，有効なtrue/falseの双方を扱います．同じ入力を参照するmatrix軸と後続条件は，run内で同じ値を共有します．任意Shellや任意文字列入力の候補を推測する処理は追加していません．

## 仕様から実装への対応

GitHub Actionsの`&&`と`||`は，単にBooleanを返す用途だけでなく，左辺の真偽によって値を選ぶためにも使われます．`inputs`のBooleanはBoolean値を保ちます．`github.event.inputs`とは型の扱いが異なります．根拠は[公式の式の説明](https://docs.github.com/en/actions/reference/workflows-and-actions/expressions)と[inputs context](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#inputs-context)です．

例えば，次のmatrixは，`mobile=true`ならAndroidだけを選び，`false`ならWindowsとAndroidを選びます．`default: true`は，利用者がfalseを指定できないという意味ではありません．これは実例の仕組みを単純化した自作例です．

```yaml
on:
  workflow_dispatch:
    inputs:
      mobile:
        type: boolean
        default: true
jobs:
  build:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        platform: ${{ fromJSON(inputs.mobile && '["android"]' || '["windows", "android"]') }}
    steps:
      - run: echo selected
```

`src/parser/matrix.rs`は，式を既存の構文木へ分解します．対応する葉は文字列literal，Boolean literal，宣言済みBoolean inputです．演算子は`!`，`&&`，`||`です．偽になるかどうかを文字列の表記だけで決めず，Boolean falseと文字列`'false'`を区別します．`'0'`も空でない文字列です．

各式が返し得る有限値を集め，JSONとして展開します．候補には「元の式がそのJSONを返す」という等値条件を保持します．候補の全直積を無条件に実行する仕組みではありません．元の式は既存のコンパイラがrun共有の入力変数で評価します．選ばれなかった候補は操作を実行せず，後続jobのneeds待機を妨げないようにします．

二つの軸が同じ入力で切り替わる場合，片方だけtrue側を選ぶ架空の組合せは実行できません．複数条件の候補を集める際には成立しない組合せを含む場合がありますが，実行時の元の式との照合によって除外します．

既存の`fromJSON(needs.prepare.outputs.matrix)`は従来の処理を維持しています．入力式の候補を，先行jobのShell出力であるかのようには扱いません．先行jobの出力未設定・不正JSONを網羅しない旨の診断は，該当するneeds output由来のmatrixに残します．

## 対照と検証

Xeonのネットワーク無効Dockerで，単体16件・回帰154件，合計170テストが成功しました．整形と全targetのClippy警告なしも確認しました．追加6件は次を検査します．

| 対照 | 確認すること |
| --- | --- |
| 入力選択とArtifactの保存・取得 | mobile=trueではWindows成果物の取得が不達，falseでは到達します．既定値だけに固定しません． |
| 二軸の相関とpush起動 | 同じ入力に反する組合せを実行しません．inputsが存在しない起動でtrue側のjobを実行しません． |
| 否定・複数Boolean入力 | desktop／preview／mobileの選択条件とstep実行の相関を確認します． |
| 型・有限性・JSONの不備 | 任意文字列input，未宣言input，非対応関数，不正JSON，matrixの型にならない候補を拒否します． |
| literalと再利用workflow | 文字列false・文字列0・引用符内の演算子を保持し，型検査済みの呼出し入力を反映します． |

追加命題の検査補助も修正しました．NuSMVは式の二重否定等を正規化し，検査順も変えるため，結果の文字列完全一致や末尾の位置で命題を識別できません．追加した1命題だけを別モデルで検査し，初期集合が非空で結果が1件あることを確認します．複数の検査ログを上書きせず，環境変数`SMV_TEST_OUTPUT`の指定時には追加命題のモデル・対応表・ログも保存します．

入力定義等に関して既存の未対応診断が残る場合は，対照テストでもunknown coverageを保持します．今回，その診断を消して完全対応と表示する処理は加えていません．

## 固定実例での変化

前回と同じ71リポジトリ・148 YAMLを，`a3c48a3`相当のバイナリと今回のバイナリで比較しました．ローカル呼出し先を含む417 YAMLの入力hashを確認しました．外部値や仮想のPR workflowは追加していません．

| 結果 | 件数 |
| --- | ---: |
| 変換成功 | 147件から148件へ増加 |
| 既に成功していた入力のSMVがバイト単位で一致 | 147件中147件 |
| 今回初めて変換できた入力 | OSS072の`publish-pet-clients.yml` |

OSS072は，Boolean入力でAndroidだけかWindowsとAndroidの双方かを選択していました．今回，その式を共通処理で受理できました．repository名を判定する専用分岐はありません．PowerShell，setup Actionの内部Cache，未知の外部処理等の診断は残ります．変換成功を，この実例全体の完全対応や安全性の判定として数えません．

この実例の生成SMVはXeonのNuSMVでも検査しましたが，45秒で時間切れとなりました．初期集合の非空性は未確認，7性質の判定は0件でした．時間切れを安全や不達には分類しません．小さな対照6件での遷移の確認と，実例全体の探索完了は別の結果です．

証拠は`outputs/input-matrix-2026-12-03/`とXeonの`/tmp/tbv-setup.6rwlAU/`に保存しています．`results.jsonl`が148入力の比較，`provenance.json`が新旧バイナリ・スクリプト・入力ツリーのhash，`all-tests.log`が170テストの結果です．`input-matrix-evidence.tar.gz`には検証済みソース，入力，モデル，対応表，追加命題のNuSMVログ，新旧バイナリを保存します．過去の失敗したテストや予備比較のログも，Xeon上に保持しています．

今回のバイナリのSHA-256は`487b840a9516e80e1b14727bd743994035583401754edacb0f7b8ec937ef5e69`，証拠アーカイブは`6118a1df8a40b358c6f92ed14c63978babccbfb2c3564677be7b57207acf9ac2`です．OSS072の45秒検査はアーカイブ作成後に行ったため，別ファイルの`oss072-input-matrix-result.json`と`oss072-input-matrix-ctl.log`に保存しています．

## 制限

任意のstring／number input，choice input，`github.event.inputs`の文字列，関数・比較を含む一般の選択式には未対応です．同じ値域であると推測してBoolean入力へ変換しません．候補の一部が不正JSONやmatrixではない型になる場合も，起動失敗の一般モデルで補わず入力エラーにします．論理的に成立しない分岐に不正値がある場合も，受理できないことがあります．

これはmatrixの候補生成と実行条件への対応です．その先のPowerShell，内部Cache，外部Action，実repositoryの設定や探索時間の問題を解消したものではありません．
