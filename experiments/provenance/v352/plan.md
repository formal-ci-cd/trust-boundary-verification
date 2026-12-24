# 第352回　jobの失敗を許容する条件の事前規則

固定標本のうち5主入力で残った理由名と，式に現れる演算だけを参考にした．入力個別の式や期待値は使わない．
修正前の比較先は `51aeb0e`．`panel352.py` の合成YAMLと期待値を実装前に固定する．

## 対応範囲

1. [jobごとの許容とmatrixの例](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idcontinue-on-error)に従い，展開時の各行で独立に決める．許容は生の失敗を消さない．stepの失敗許容，fail-fast，needsから許容済み失敗を見る既存の仮定は変更しない．
2. [利用可能なコンテキスト](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#context-availability)のうち，ここでは既知のmatrixのドット参照だけを使う．直積，exclude，include適用後の値を文字列化する前に読む．式は元のjobに書いた単一の `${{ ... }}` だけを読む．参照した値の中身を式として読み直さない．
3. [リテラル・演算・contains](https://docs.github.com/en/actions/reference/workflows-and-actions/expressions)を次の部分集合に限る．引用符は単一引用符で，内部の引用符は二重化する．括弧，否定，等値と非等値，論理積，論理和をこの順の優先度で扱う．論理積と論理和は選ばれた値を返す．空文字，null，false，数値0は偽．文字列同士の比較と部分文字列のcontainsはASCIIの大小を区別しない．containsの引数は文字列，真偽値，null，安全な整数を文字列化する．配列の要素検索は含めない．
4. 異型の等値比較は数値変換を使う．null，false，空文字は0，trueは1．文字列はJSONの安全な整数と明らかに数でない語を扱う．数でない語は数値に等しくない．数値らしいが表記や丸めの解釈が分かれるもの（小数，指数，先頭0，16進等）は拒否する．数値は絶対値が2の53乗未満の整数に限る．
5. 省略，固定Booleanと従来のtrue/false表記を維持．静的な式は最終値がBooleanのときだけ新規対応する．不正な式，未解決の値，matrix以外の参照，型の解釈に疑義がある入力は `unsupported-job-failure-policy`．未選択の枝でも構文と対応範囲は確認する．欠損プロパティには公式の空文字規則があるが，値が入手できない候補と欠損を混同しないよう，今回は拒否に残す．

## 判定

`panel352.py` は既存CLIを使い，生成したSMVに対応するmanifestから全行のjob許容フラグを順に照合する．省略されたfalseはIRの既存のシリアライズ規則として補う．拒否例は終了失敗かつ指定診断が必要．別の失敗，応答欠損，行不足は不一致．修正前と後を別集計し，参照先の実例への有効性は主張しない．実workflowは実行しない．
別に，恒久テストの小型2ワークフローで「送信が生の失敗に到達し，該当行だけの失敗が許容される時に限り成功条件の後続が実行される」を検査する．
