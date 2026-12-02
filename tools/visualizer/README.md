# Workflow Model Viewer

既存Rust変換器が生成したjob・stepの遷移規則を図にし，NuSMVの経路と元YAMLを並べて確認するローカルWebツールです．入力workflowのShellやActionは実行しません．

## 起動

リポジトリのルートから実行します．ホストへPythonの依存やRustを追加しません．既存の`tbv-rust-dev:local`がない場合だけ，先に開発用imageを作ります．NuSMVの配布物は既存Dockerfileと共通です．

```sh
docker build --platform linux/amd64 --target development -t tbv-rust-dev:local .
```

可視化用imageを作り，起動します．追加のPython依存はコンテナ内だけへ入ります．初回のビルド時間は環境に依存します．

```sh
docker build --platform linux/amd64 -t tbv-visualizer:local -f tools/visualizer/Dockerfile .
mkdir -p outputs/visualizer
docker run --rm --platform linux/amd64 --name tbv-visualizer \
  -p 127.0.0.1:8765:8765 \
  --mount type=bind,source="$PWD/outputs/visualizer",target=/results \
  tbv-visualizer:local
```

[http://127.0.0.1:8765/](http://127.0.0.1:8765/)を開きます．停止は起動した端末でCtrl+Cです．公開portは必ず`127.0.0.1`へ限定してください．YAMLや結果を公開サービスへ送信する機能はありません．

Xeonで起動する場合は，同じDockerコマンドをXeon上で実行し，Macの別端末から転送します．

```sh
ssh -N -L 8765:127.0.0.1:8765 iisec@iisec-xeon
```

## 確認手順

1. 「2ファイルの例を開く」→「モデル生成」を押します．図の矢印はコンパイラの実際の更新規則を投影した候補です．到達可能性の証明ではありません．
2. 「性質への反例」で「権限付きjobによる内容利用」を選び，「経路を生成」を押します．反例が得られた場合に経路を確認できます．「例示経路」はモデルの制約を満たす一例で，安全・危険を判定する機能ではありません．
3. 「1つ進む」「1つ戻る」または位置スライダーを操作します．下部のスイッチで「job・step図」と「SMV状態列」を切り替えます．どちらも一回の操作はSMVの一遷移です．遷移前の位置と選ばれたjobから，処理したYAMLブロックを強調します．初期状態とidleでは，実行したstepを強調しません．自動再生と速度設定はありません．
4. ノードを選ぶと元YAMLと更新条件を確認できます．右欄では状態差分，実効write権限，履歴，未対応診断を確認します．緑の破線は成功した復元の履歴で，後続stepでも残ります．復元先jobでwrite権限付きの未信頼な内容利用を観測すると，そのjobへの未信頼な復元線と利用したノードを赤にします．巻戻しでは，その位置までの履歴と色へ戻ります．
5. 自分の入力では「YAMLを追加（複数可）」で関連するYAMLを追加し，「開始workflow（run0）」を選びます．一括選択と1ファイルずつの追加に対応します．Macでは選択画面で⌘を押しながら複数を選べます．選択済みの件数と本文タブで確認できます．原本が足りない場合は生成エラーを表示します．条件を変更した場合はモデルを生成し直します．入力順とrunの対応は「解析情報」で確認できます．

同名・同内容のファイルを再選択しても重複しません．同名で別内容の場合は，既存の入力を保持してエラーを表示します．入れ替える場合は「YAML選択をクリア」を押してください．ディスク上のファイルと保存済み解析は消しません．解析条件の設定も保持します．

遷移数・上限秒の画面入力はありません．解析にはサーバーの既定値（例示経路は最大40遷移，NuSMVは30秒）を使います．探索条件は保存ログで確認できます．時間切れを不達とは扱いません．

「SMV状態列」では，選択した経路の全状態を別々のカードで表示します．同じjob位置に留まる状態やidleも省略しません．状態番号，jobのPC，変数差分，ループ開始位置と，矢印に対応する入力を確認できます．カードを選ぶと元YAMLに加え，右欄の全値と加工前のSMV記号・値，直前の遷移入力を確認できます．切替によって位置や経路は変わらず，NuSMVの再実行も行いません．モデル全体の全到達状態を列挙する機能ではありません．SMVの一遷移内の変数更新は同時であり，代入ごとの中間状態は作りません．反例は違反に到達した時点で終わる場合があります．

赤は復元先jobでの利用観測を表します．複数の保存物を復元したjobで，個々の保存物のどれを使ったかまでは断定しません．完全性チェックと未知処理の「読み得る」という近似は赤にしません．Cacheの検索だけを行うlookup-only，miss，skip，未復元の失敗では緑線を追加しません．digest検査の失敗前に展開が完了した場合は，復元の線を残します．

再利用workflowのローカル参照は，呼出し元と呼出し先のファイルを同じディレクトリから選んでください．外部参照の原本は詳細欄へ`owner/repo/.github/workflows/file.yml@REF=選択ファイル名.yml`と指定できます．取得を自動実行しません．画面はYAMLの編集には対応していません．

## 処理と保存物

| 場所 | 処理 |
| --- | --- |
| `src/compiler.rs` | 通常の変換と共通の規則を，`--export-transitions`指定時だけ別JSONへ出力します．実効write権限を観測用のDEFINEとして追加します |
| `src/simulation.rs` | NuSMVの`pick_state`と`simulate`で例示経路を生成します |
| `tools/visualizer/server.py` | 非同期の変換・探索・中断と，入力・モデル・結果の保存を行います |
| `tools/visualizer/model.py` | Rustの元位置とYAMLイベントの行範囲を対応付け，遷移前のPCとactorから表示位置を決めます |
| `tools/visualizer/static/` | 図，元YAML，状態差分と経路の手動移動を表示します |

各解析は`outputs/visualizer/<解析ID>/`へ保存します．生成時は入力YAML，条件，`model.smv`，`.map.json`，`.transitions.json`，`view.json`，標準出力・診断を保存します．探索時は`nusmv.log`，`result.json`を保存します．入力・compiler・モデルのSHA-256を記録し，変更済みモデルや画面で無効化した古い結果を再生しません．中断・失敗の診断も残します．再起動後の保存結果の再読込み画面は未実装です．

## 確認と制限

Rust全テストと可視化テストはXeonで実行します．Pythonテストは実CLI・NuSMVを呼びます．環境変数がない場合は結合テストをskipするので，skipした実行を検証完了と数えないでください．

```sh
VIZ_COMPILER=/path/to/workflow-smv VIZ_NUSMV=/path/to/NuSMV \
  python3 tools/visualizer/test_visualizer.py -v
node tools/visualizer/test_controls.js
```

JavaScriptテストは最小DOMを使うイベント処理の単体テストです．`VIZ_RESULTS`に保存済みの解析ディレクトリを指定すると，2ファイル例の実NuSMV反例を使った復元・利用・巻戻しの色表示も検査します．実ブラウザーの描画確認とは区別します．初版はCTL検査と例示経路に対応します．BMCの起動，任意Shell命令ごとのアニメーション，全状態の列挙図は対象にしていません．未決・時間切れ・初期状態なし・未対応診断を安全とは扱いません．大きいモデルの生成・探索は時間がかかる場合があります．
