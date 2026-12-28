# 1本のYAMLが，どのようにSMVになるのか

**8行目でファイルができる．9〜10行目でそのファイルを成果物として保存する．** この2つを別々の変数にする理由と，どの条件で値が変わるのかを追う．

[画面で8行目から読む](http://127.0.0.1:8765/?lesson=1#write) ／ [9〜10行目を見る](http://127.0.0.1:8765/?lesson=1#save) ／ [保存をスキップする](http://127.0.0.1:8765/?lesson=skip#save)．画面が開かないときはリポジトリ直下で `./tools/visualizer/start.sh` を実行する．本文だけでも読める．

## 1．入力は何か

[source.yml](source.yml) の10行をそのまま使用する．

```yaml
name: Notebook
on: pull_request
jobs:
  send:
    runs-on: ubuntu-latest
    permissions: {contents: read}
    steps:
      - run: echo alpha > note.txt
      - uses: actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02
        with: {name: note, path: note.txt}
```

まず，2種類の名前を区別する．

- `note.txt` は，send の作業ディレクトリに置くファイルの名前．
- `note` は，そのファイルを入れて保管するArtifactの名前．

今回は送信側のYAMLだけを使う．別に[実行条件](sender-only.json)で外部forkからのPR，通常操作の成功，取消しなし等を指定した．`pull_request` と書かれただけで外部forkとは決まらない．ファイルの存在はこの例では `echo` の書込みから導く．

### 変換の途中で何を見るか

```text
source.yml の8行目
   │  シェルの対応命令を読む
   ▼
Program の中の Write(note.txt, "alpha\n")       ← 操作を表すIR
   │  ジョブ・ステップの位置，実行条件，書込み先を割り当てる
   ▼
条件が成立したらファイルの次の値を変更する        ← 遷移規則
   │  各変数の規則を case の枝として書き出す
   ▼
next(file_j0_…) := case … esac;                 ← SMVのテキスト
   │  初期状態からこの規則で進める状態を調べる
   ▼
NuSMVが示した経路では，S2でファイルが初めて存在する
```

IRは「何をする処理か」を構造化したデータである．遷移規則ではそこに「いつ，どの変数を，どの値にするか」が加わる．どちらもコンパイラが構築する．JSONは内部のデータを観察するために出力したもので，変換時にいったんJSONファイルを書いてから読み戻しているわけではない．

## 2．最初の7行を読むと，どんな変数が必要になるか

出力される `model.smv.map.json` のうち，`ir` がワークフローの中間表現である．下表の配列の添字は0から始まる．

|YAMLの行|IRに入った値|SMVでの使い方|
|---|---|---|
|1〜2| `ir.workflows[0].name = "Notebook"`，`triggers[0].event = "pull_request"` |実行番号0に `event_r0` を割り当て，イベントの初期条件を作る．Notebook という名前自体を状態変数にはしない|
|3〜4| `ir.jobs[0].id = "send"`，`run = 0` |このジョブの現在位置を `pc_j0` とする|
|5〜6| `runner_os = "Linux"`，`permissions.contents = "read"` |実行環境や権限の条件に使う．これらの行はPCを進めない|
|7| `ir.jobs[0].steps` に2要素|次の実行位置を s0 と s1 に分ける|

実際のSMVの20，39，151行は次の通り．各行は別々の宣言区画にある．

```smv
  actor : 0..1;
  pc_j0 : {waiting, s0, s1, done, failed, skipped, cancelled};
  init(pc_j0) := waiting;
```

`actor` は今回どのジョブを進めるかを選ぶ入力．0は待機，1は最初のジョブを選ぶ．`pc_j0` はジョブ0の「次に何を実行するか」を記憶する変数．したがって s0 にいるときはまだ最初のstepを終えていない．

## 3．8行目の echo はどう変換されるか

### YAML → IR

```yaml
- run: echo alpha > note.txt
```

`ir.jobs[0].steps[0].operations[0]` を取り出すと次のようになる．

```json
{
  "kind": "Program",
  "program": {
    "instructions": [
      {
        "Write": {
          "path": {"Literal": "note.txt"},
          "value": {"Literal": "alpha\n"}
        }
      }
    ]
  }
}
```

`Program` は対応するシェル命令の列，`Write` はファイルへの書込み，`Literal` は値が固定されているという意味．echo が通常付加する改行も値に含まれている．Rustがこのシェルコマンドを実行することはない．

### IR → 遷移規則

ファイルの存在を表す変数は次の名前になる．

```text
file_j0_v2f776f726b73706163652f6e6f74652e747874
│    │  └─ v ＋ /workspace/note.txt をバイトごとに16進数にした文字列
│    └─ ジョブ0の作業領域
└─ ファイルの存在
```

名前の後半は元に戻せる．例えば `2f` はスラッシュ，`77` は w である．以下ではこの長い名前を説明用に **F** と書く．同じ接頭辞に `_untrusted` を付けた変数は未信頼由来の印である．この例ではIRにある文字列全体をファイルの状態変数として保持する必要がない．

`model.smv.transitions.json` の `updates` を見ると，ファイル用の規則の1組は次のようになっている（68〜73行の抜粋）．

```json
[
  "((actor = 1 & pc_j0 = s0) & (TRUE & (!(had_failure_j0) & !(cancelled_j0))))",
  "shell_expr_0"
]
```

最初の文字列が条件，次の文字列がその条件で使う値である．ここで `&` は「かつ」，`!` は否定．この条件を **G** と略すと，G は「send が選ばれ，次が echo で，stepの条件が成立し，先行失敗も取消しもない」．`shell_expr_0` の定義はSMVの48行目に出てくる．

### 遷移規則 → SMV

実際の87〜90行は次の通り．

```smv
  next(file_j0_v2f776f726b73706163652f6e6f74652e747874) := case
    ((actor = 1 & pc_j0 = s0) & (TRUE & (!(had_failure_j0) & !(cancelled_j0)))) : shell_expr_0;
    TRUE : file_j0_v2f776f726b73706163652f6e6f74652e747874;
  esac;
```

先ほどの2つの文字列がコロンを挟んでそのまま88行目に入っている．その次の行は，条件に当てはまらなかった場合の自己保持である．

説明用に記号を短くすると次のようになる．

```text
shell_expr_0 = G が真なら TRUE，そうでなければ現在の F
次の F       = G が真なら shell_expr_0，そうでなければ現在の F
```

今回の経路では F が FALSE で，G が真になる．したがって次の F は TRUE である．

**同じ1行からPCの更新も生じる．** こちらは `updates.pc_j0[2]` の実物と，生成されたSMVの155行目を上下に並べると分かりやすい．

```text
遷移規則  ["(actor = 1 & pc_j0 = s0)", "s1"]
SMV        (actor = 1 & pc_j0 = s0) : s1;
```

F の更新とPCの更新は，同じ更新前の状態を見て同時に起きる．PCを先に s1 にしてから F の条件を判定すると，条件にある `pc_j0 = s0` を満たせなくなってしまう．この同時更新がSMVを読むときの要点である．

## 4．9〜10行目では，どんな状態が増えるか

### YAML → IR

`ir.jobs[0].steps[1].operations[0]` は次のようになる．

```json
{
  "kind": "Upload",
  "name": "note",
  "paths": ["/workspace/note.txt"],
  "include_hidden_files": false,
  "if_no_files_found": "warn",
  "overwrite": false
}
```

`uses` と `with` は，合わせて1個のUpload操作になる．相対パスを作業領域のパスに揃え，YAMLに書かれていなかった既定値も入っている．

コンパイラはこの保存箇所に **object_0** を割り当てる．`model.smv.map.json` の `objects[0]` には job が0，step が1，name が note と記録される．`members[0].source_file` を見ると，8行目で説明した F の正式な変数名が入っている．したがって，書込みと保存が同じファイルを参照していることを確認できる．

### IR → SMV

今回の1回だけの通常保存では，SMVの107〜111行の条件を整理すると次の意味になる．これは説明用の簡略式である．

```text
初期値　object_0 = FALSE
保存条件 = send の手番 かつ PC が s1 かつ step が実行可能
           かつ F が TRUE かつ object_0 はまだ FALSE
次の object_0 = 保存条件が真なら TRUE，そうでなければ現在の object_0
```

`object_0` は保存世代の存在，`object_0_untrusted` はその由来，`untrusted_saved` は未信頼由来の保存が一度でも発生したという履歴である．このモデルではPR起点を未信頼由来とする．文字列 alpha に危険な内容があるという意味ではない．

## 5．NuSMVは何を検査したのか

コンパイラが出力した9式のうち，今回は次の式を選んだ．単独入力の既定の主式とは異なる．

```smv
CTLSPEC NAME no_untrusted_saved := AG !untrusted_saved;
```

「すべての経路で，常に，未信頼由来の保存履歴がない」と主張してみる．NuSMVがこの主張を崩す経路を1本見つけた．

|経路の状態|直前に起きたこと|pc_j0|F|object_0|untrusted_saved|
|---|---|---|---|---|---|
|S0|初期状態|waiting|FALSE|FALSE|FALSE|
|S1|ジョブ開始|s0|FALSE|FALSE|FALSE|
|S2|echo 成功|s1|TRUE|FALSE|FALSE|
|S3|Upload 成功|done|TRUE|TRUE|TRUE|

大文字の S2 は経路の3番目の状態．小文字の s1 はジョブ内の2番目のstepをこれから実行するという値．S3で履歴が TRUE になったので，`AG !untrusted_saved` は **FALSE** になる．「保存できる経路がある」と読める．

### 理解の確認

9行目の直下に `if: false` を足す．どの段階で差が出るだろうか．

<details>
<summary>実際に再変換・再検査した結果</summary>

- IRではUploadが残る．その外側の `steps[1].condition` が空文字から文字列 `"false"` になる．
- SMVでは109行目の `pc_j0 = s1` に続く条件の一部が TRUE から FALSE に変わる．PCが s1 に進んでも保存条件は成立しない．
- 終了例では F は TRUE，object_0 と untrusted_saved は FALSE．ジョブは done．
- NuSMVは `AG !untrusted_saved` に TRUE と回答した．終了例の観察と，全経路に対するこの判定は別々の照会である．

</details>

ここまでで確認できたのは保存までである．次に[受信側を1本加える](README.md)と，「どの世代を受け取ったか」と「受け取った側の権限」を状態と結び付けられる．そこで初めて本研究の主式 `AG !pr_artifact_boundary` を検査できる．

---

### 同じ結果を手元で出す

リポジトリ直下で以下を実行する．CargoとNuSMV 2.7.0を使用．実際のworkflowやシェルは実行しない．

```sh
cargo build --locked --release
mkdir -p outputs
out=$(mktemp -d outputs/one-yaml.XXXXXXXX)
target/release/workflow-smv compile examples/validated-transfer/source.yml \
  --scenario examples/validated-transfer/sender-only.json \
  --export-transitions --trace-uses --output "$out/model.smv"
target/release/workflow-smv verify "$out/model.smv" --timeout 30 --log "$out/nusmv.log" > "$out/checked.json"
echo "$out"
```

本文の行番号はこの例のこの出力に限る．`model.smv.map.json` の `ir`，`model.smv.transitions.json` の `updates`，`model.smv` の `next`，`checked.json` の `witnesses` の順に読む．初期状態の存在を確認した．空のCache在庫という仮定の診断があり，検査状態は `completed-with-unknown-coverage`．任意のGitHub Actionsの動作まで保証しない．

実装を追う場合は，[Writeの解釈](../../src/compiler/programs.rs#L1527)，[保存の条件](../../src/compiler.rs#L3950)，[PCの更新](../../src/compiler.rs#L5473)，[SMVへの書出し](../../src/smv.rs#L210)が対応する．
