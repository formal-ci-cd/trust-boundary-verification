# 第325回　Composite・matrixの意味保存と拒否条件

第309回・第317回を実装した担当が，合成入力に対して変換上の不足を探す追試．実OSSには適用しない．JSON形式のYAMLを読み，記述したShellやActionは実行しない．検査対象はc7f600fのRust実行物とNuSMV 2.7.0である．

[入力と予測](panel325.py) 174設定のSHA-256は `c1f9d3d512ce3b40b6d4d15f4134a4ade466ba11e542b043418c196cd52d3478`．次の5群は分母を別に扱う．

1. 内部出力を使う2回の呼出し，出力元のskip，出力元の成否に基づく保存条件から24種類を作り，直接記述・Composite・内部ID改名の3形態を照合する．計72設定．保存時のstep位置と名前を観測し，同名保存が2回とも有効な場合は先着だけが残る．
2. 記号化の有無，出力の明示・不透明・対象キーの不在，固定部付きと出力単独を組み合わせ，直接記述と展開後を18組36設定で比較する．実在の判定には加えず，診断の有無・対応した位置・SMVの一致を検査する．
3. Compositeの前方参照，ID衝突等10入力と，matrixの引用不備，未定義，読取りによる再設定，外部生成等14入力では変換を拒否する．
4. matrixの2イベント×11表現は各入力で，事前指定した1種類の名前だけ保存可．再出力，出力後の変数変更，分岐の直後の上書きを分ける．
5. 生成側のShell指定範囲3種×6種類とWindowsの2種類．局所変数の規則はbash/shを対象とし，Python，cmd，pwsh，任意のtemplate，Windows既定で同じ意味を与えない．7設定は保存可，13設定は拒否を期待する．

空集合・無回答・実行エラーは不達としない．単なる未対応の診断があっても対象外の保存候補が生成された場合は，その候補の到達性を別に点検する．

## 追加対照

最初の174設定で解釈系が不適合な13設定にも保存物が生じた．修正前に次の追加テストを固定する．既存の `shell::parse_with` は後続命令のある失敗時の処理を判定しており，命令が失敗しないとみなされる代入と末尾出力だけならfail-fast条件を課さない．`set -e` という行があっても，そのテキストを実行する解釈系の根拠にはならない．

- [GitHubのShell選択](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idstepsshell)の優先順を確認する．明示のbash/sh，既定のLinux/macOSでは受理．Windowsの既定，OS不明の既定，cmd，pwsh，Python，テンプレートは拒否．Windowsで明示されたbashは受理する．
- workflow，job，stepで設定が異なるときは，step，job，workflow順で決める．生成jobの式に適用し，消費jobが別のShellかどうかは関係しない．`set -e` を含む合成入力も比較する．
- 修正対象は第317回で追加した局所変数から生成したmatrixに限る．全Shellの検証を意味しない．

恒久対照を追加した実装前の tests/regression/input_matrix_cases.rs のSHA-256は `00d1d30c2bf47ac125b46e3bd37e5906f24475844c61ba258f08fed12000f8b0`．
