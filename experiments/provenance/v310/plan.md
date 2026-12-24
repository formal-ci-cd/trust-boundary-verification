# 第310回　入力の構造を分けた合成対照の事前計画

## 何を検査するか

固定した受信定義が，外部PRで保存された世代を受け取り，その受信jobに保存jobが持たない実効 `contents: write` があるか．出所不問の受渡しも測る．書込みそのものやファイル実行の有無は問わない．実際のGitHub Actionsを実行しない．

過去の研究の議論と結論を知る別担当が，変換器・SMV・過去の評価表や正解導出コードを新たに読まず，以下の仕様から合成対照を作る．伝達済みの設定キーと5段階の順序だけを利用する．二重盲検，独立した人手評価，実環境の観察には該当しない．

## 入力を分ける規則

1. 開発用は2送信jobが同じ名前を条件で使い分け，1受信jobが取得する．送信間に依存なし．
2. 未使用の評価用は3送信job・2受信job．依存関係を持つ2層に分け，2つの異なる名前を使用し，条件付きの同名の保存箇所を含める．両方・片方・どちらも受信しない条件を含める．
3. 感度分析では2送信jobの保存順を固定し，後続の上書きが成功する場合と，削除前に中止する可能性を追加した場合を区別する．この群を精度に含めない．
4. 開発用で変換規則と計測手順を検証し，修正版の指紋を固定してから評価用を開く．結果観測後に修正したときは開封済みの再試行として記録する．未知，検査不能，時間切れは陰性に含めない．全設定の入力・期待値・分割を検査前のコミットに固定する．

## 仕様と仮定

- [公式upload-artifact v4](https://github.com/actions/upload-artifact/blob/v4/README.md#overwriting-an-artifact) の保存世代は不変．上書き成功時には旧世代がなくなる．本対照で別の保存箇所からの同名の通常保存は条件が排他的．
- [workflow_run](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#using-data-from-the-triggering-workflow) のcompletedで取得側を起動する．[公式download-artifact v4](https://github.com/actions/download-artifact/blob/v4/README.md#download-artifacts-from-other-workflow-runs-or-repositories) は起動元のrun ID，token，対象名を指定し，受信側にactionsの読取りを与える．同一リポジトリで，当該runの保存物のみを扱う．
- [権限指定とforkの制限](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#how-permissions-are-calculated-for-a-workflow-job) に合わせてjob単位で明示する．privateリポジトリで受理済みのPRを仮定し，外部PRのときだけ書込みトークン送付の設定を変える．権限は実行中に変化しない．
- [githubの文脈](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#github-context)上の名前を用いる．本対照では起動元PRのheadと受信側のリポジトリのフルネームが等しい場合だけ同一リポジトリとする．欠損や改名は扱わない．
- ファイルは固定テキスト1個．通常の処理は成功，キャンセルなし，期限切れや第三者からの削除なし．受信側は許可された場合に対象を必ず選択する．上書き失敗時の旧物保持は感度分析の仮説で，サービスの実装に関する断定ではない．

## 採点

外部PR，対象世代の保存，その復元，書込み可能な受信側への復元，同じ世代の保存元にない書込み権限を持つ受信側への復元の順で5問を記録する．1問ごとに条件が全て同じ実行・同じ世代・同じ受信jobで成立することを要求する．保存は途中の状態も含む．別に全ての保存元と復元先の組について，外部PRを条件としない受信履歴を照合する．入力単位，経路単位，質問単位を分ける．処理不能・候補未表現・回答欠落がある場合，回答の揃った組と区別する．
