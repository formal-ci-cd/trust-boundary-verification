# 現行Rust版での安全性再検査　2026年12月14日

**20入力の2性質すべてにモデル内の回答を得た．公開修正5組で，この2性質が修正前後で変化した組は0組だった．** 全入力に `unknown-coverage` が残る．実際の危険性を判定できた件数には換算しない．

[入力別の回答・時間・ハッシュ](induction-results.csv) ／ [提案手法・CodeQL・zizmor・参照判定](comparison-induction.csv) ／ [以前の全工程](xeon-results.md) ／ [旧評価との対応](../../../stage4/october/README.md)

## 1．検査したもの

実装は `8171df9`．Rustの変換部分は前回の `2b37eaa` と同一．固定20入力の71 YAMLをMacで再変換し，入力SHA-256とオプション，workflow数，XEON上の生成済みSMVとのバイト一致を20件すべて確認した．実際のワークフローや外部Actionを起動していない．旧評価データは変更していない．

|対象|入力数|権限付き未信頼利用が明示的に到達|不透明処理の読取り候補を含む利用可能性に到達|
|---|---:|---:|---:|
|公開修正5件の前後|10|0|2（SPIRE両版）|
|比較用の固定標本|10|0|1（P03）|
|計|20|0|3|

各列の残りはモデル内で不達．P03は仮定に依存する読取り候補で，真値のない標本．実際の問題の発見件数に含めない．到達した3件は反例の終端までにモデルの可能利用フラグが真となったことを確認した．他の性質，遷移関係の全域性，到達状態数の計算は今回の完了条件に含めない．

## 2．検証の完了と修正の識別を分ける

- RSSHubとactions/attestは取得権限の診断が両版にある．attestでは後続の制御値の由来を判定しきれない．SPIREでは両版ともデータ読取り候補が残る．このことだけで対策後も危険とは言えない．
- rustc_codegen_gccは旧試行で前後とも12時間で時間切れ．同じSMVへの追加試行で修正前4.336秒，修正後4.674秒で両性質に回答した．しかし外部の保存元が入力に含まれず，追跡対象の保存オブジェクトは両版0件．Ciliumでも両版0件．不達を対策成功の証拠にはしない．
- 別枠の既知例TanStackでは[代表ファイルと鍵の一致などを仮定した2ファイル検査](../../../stage4/october/tables/tanstack.csv)で，対策前に保存・復元・読取り可能性が同一実行で成立し，対策後に対象の復元が不達．両版で生成と利用側の実行可能性を確認．同じRust実行物の既存の再検証記録を使った．7ファイルの追加試行と混ぜない．
- 比較表は[前回の分類](comparison.csv)の提案手法欄を更新．静的解析は固定入力の保存済み出力を再照合した．CodeQLとzizmorの再起動はしていない．全警告数は対象経路の検出件数ではない．独立した真値の確認が済んでいないため，精度や優劣の結論は出せない．

## 3．回答の採用条件

NuSMV 2.7.0で状態フラグ `privileged_untrusted_use` と `possible_privileged_untrusted_use` を扱う．検査対象は初期状態からの有限ステップで当該フラグが真になる状態が存在するかどうか．時相論理全般の検証法の同値性を主張しない．

1. [従来の直接検査](safety_only.py)は初期状態の存在と `AG !flag` を検査する．10:44 JSTの記録は11入力22回答で，今回の採用判定と22件すべて一致．そのうち1項目は次の単独検査では未決だった．旧来の12時間全工程とは別測定．
2. [SATによる帰納法](induction.py)で各SMVを変更せず，初期状態の存在を `FALSE` の反例で確認し，`check_invar_bmc_inc -a zigzag -k 32` で `!flag` を検査した．明示的な証明32件，反例3件，未決5件．上限内に反例がなかっただけでは不達に含めない．NuSMVの正常終了，照会名と順序，回答数，反例時の対象フラグを照合した．
3. [補助条件を含む帰納法](strengthen.py)で，未決5件と反例のある3件を検査した．対象フラグを B，ファイルの共有や未信頼由来などを表す補助的な状態条件を C とすると，検査式は `!(B | C)`．この式が全到達状態で成立すれば `!B` も成立する．Cを仮定として入力に追加していない．反例が補助部分だけを破る場合もあるため，この強い式の反例からBの到達を推定しない．
4. 補助条件の候補は結果を見た後に考案した．更新式から参照される共有フラグ，未信頼フラグ，保存オブジェクトの由来を機械的に列挙し，元のSMVに対してzigzagとdualの前向き検査が同じ式を明示的に証明した場合だけ採用した．P01・P02・P04・P05・P08で証明が成立．反例があった3件を不達に分類した例は0件．両方式は同じNuSMVを使っており，別の検証器による追試は未実施．

[集計器](induction_audit.py)はSMV・照会・ログのSHA-256，生成した補助条件，NuSMVが返す式全体と極性を照合する．CSVの `explicit` と `possible` が最終的な到達判定．`possible_zigzag=unknown` は単独検査で未決．`strengthened_indices` は成立した候補のゼロ始まり番号．`none` は採用候補なし，`NA` は未実施．直接検査と帰納法のどちらも回答を得たセルは矛盾があれば集計を停止する．

## 4．追加の対照と実行時間

[合成20条件](../../../stage4/transfer/README.md)を現行版で再測定した．個別観測240/240，両ファイルの順序を含む同一実行20/20，ローカルとの読取り述語80/80，内容ハッシュ160/160が一致した．[成功条件付きの追加検査](../../../stage4/transfer/invariant-plan.md)でも80時点で前提に到達し，期待との相違に到達した時点は0，意図的に予測を反転した対照20件はすべて到達した．ローカルのファイル操作でGitHubの実効権限を再現したわけではない．

XEONの並列バッチで，深さ32の20入力は10:47:26〜10:49:30，補助条件の8入力は10:55:02〜10:55:08 JSTに実行した．1入力の最長実測はそれぞれ123.063秒，5.430秒．探索，補助条件の考案，転送，コンパイルは含まない．以前の試行は別の工程を含むため，両者を単純な速度比にはできない．

10:57 JST時点で，従来の直接検査，旧稿の補足8入力，深さ128の追加試行はXEONで継続している．今回の40回答には深さ128の途中結果を使っていない．[追加試行](induction_dual.py)のログを後で `--dual` 付きで再集計できる．

## 5．再現

固定入力，前回の実行ファイル群，NuSMV 2.7.0，Cargo依存キャッシュがある環境を使用．生ログとSMV，入力はGit管理外．Mac上の今回の出力先は `outputs/current-eval-8171df9`．

~~~bash
set -eo pipefail
export PYTHONDONTWRITEBYTECODE=1
e=experiments/public-cases/registry/evaluation
r=outputs/registry-eval-f8bd432/packet
a=outputs/current-eval-8171df9
f=outputs/xeon-final-20261214-502b521/wide/long
c=outputs/paper-replay-64da59f/snapshot5/safety-v1/data/run
python3 -m unittest discover -s "$e" -p 'test*.py'
python3 "$e/induction_audit.py" "$a" "$r" "$c" | diff -u "$e/induction-results.csv" -
cargo build --offline --locked
python3 "$e/rebuild_frozen.py" target/debug/workflow-smv "$r" "$f" "$(mktemp -d)/compile"
~~~

XEONでは前回のrun01直下の新規ディレクトリ `induction-v1`，`induction-v2`，`induction-v3` に `induction*.py`，`strengthen.py`，`safety_only.py`，`xeon-results.csv`，`induction.sh` を置く．[起動用シェル](induction.sh)の引数はそれぞれ `zigzag`，`dual`，`strengthen`．v1が完了してからv2，v3を実行する．各試行でネットワークを無効化し，NuSMVの上限は1入力43,200秒．v1とv3の `data/run` をMacの出力先の `final-induction-v1/run` と `final-induction-v3/run` にコピーする．SMV本体は再生成した `compile/` とハッシュで照合できる．
