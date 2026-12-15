# 補足実験　選択式の違いによる検査負荷と，既存資料の再利用範囲

[本体](README.md) ｜ [比較計画](priority-plan.md) ｜ [測定値](priority-results.json) ｜ [既存入力の照合](archive-comparison.json)

## 最大時刻を制約で表す

同じscopeとキーの順位に属する候補について，利用可能性を g，保存時刻を t とする．[実装](../../../src/compiler/priority.rs)は，最大時刻 m を補助入力に置き，次の2条件をTRANSで要求する．時刻の下限は0である．

~~~text
すべての i に対し，g(i) → t(i) ≤ m
m = 0 ∨ ある i で g(i) ∧ t(i) = m
~~~

空のときは第2条件から0．有効な時刻がすべて0の場合も0だけが残る．正の時刻を含む場合は第1条件で最大値以上，第2条件で実際に存在する時刻以下となる．従って元の状態と入力に対して m が一意に存在し，補助入力を取り除くと元の候補が残る．選択時には上位の順位に候補がないこと，有効であること，時刻が m と等しいことを要求する．同率の候補は元の選択入力で区別できる．

[単体検査](../../../src/compiler/priority.rs)では自由な6つの候補条件と5つの時刻（0〜3）の全65,536初期割当てに対し，従来の比較と，最大時刻を求める平衡木・補助入力の2方式を照合した．候補順を反転した2通りで，6候補 × 2方式 × 2順序の計24性質が成立し，全域性も確認した．同じパス・同じ内容・同じ信頼度のCacheの24入力でも，元の選択・受信・読取りと照会結果が一致した．

## 全遷移を残す構造検査

いずれも前回大きかった2モデルを選んだ追試．保存条件の共有を併用した．初期状態専用の分岐削除は使わず，全遷移を保持してNuSMV 2.7.0 Linux版で検査した．実行したのは深さ1の2照会である．

|Job数|SMV本体|補助入力|経過時間|コンテナのメモリピーク|1遷移と最初のStepへの進行|
|---:|---:|---:|---:|---:|---|
|32|6,622,048 B|96|7秒|0.89 GiB|両方確認|
|121|77,964,233 B|288|170秒|17.44 GiB|両方確認|

時間はコンテナ内でのNuSMV起動から終了までの秒単位の差．メモリはcgroupの `memory.peak` であり，RSSやホスト全体の使用量とは異なる．観測用DEFINEを足した後の入力をハッシュで照合した．前回の別方式とは照会数，計算機やメモリ条件が一部異なる．この計測だけで速度比や全体の安全性検査時間を推定しない．

## 過去の比較結果を使える範囲

[固定済みの入力](../../public-cases/registry/README.md)を旧実装と今回の実装で再変換し，SMVのSHA-256を確認した．本実験では新たな脆弱性調査や公開入力への安全性照会を行っていない．

|比較対象|入力版|直近の保存SMVと一致|
|---|---:|---:|
|比較用10件|10|10|
|公開修正5組の前後|10|9|
|TanStackの既知例，仮定付き|2|2|
|計|22|21|

比較表の previous と current は初期のXEON記録，previous_boundary と current_boundary は後の固定版との一致を表す．RSSHubの2件は初期版と異なるが，直近の固定版と一致した．TanStackは同じ仮定付き入力を使った．修正前のactions/attestは今回の変換で文字列連結の診断が増え，モデルも変化した．その版の既存回答は新しいモデルの回答として扱えない．モデルが同じ他の21版でも，照会・前提・検査の打切り状況が同じ範囲だけを再利用できる．

## 再現

[本体の準備](reproduce.md)で設定した変数を使う．`B` は追加モードを含むビルドを用いる．

~~~bash
cargo test --locked --offline --lib empty_and_tied_epochs_keep_the_pairwise_winners
cp "$B" "$W/constraint"
python3 "$P/twin_lineage.py" "$B" "$W/constraint-twins" --constrained
python3 "$S/priority.py" "$V" "$W" "$B" "$W/priority"
python3 "$S/archived.py" "$V/final" "$B" "$W/review" outputs/registry-eval-f8bd432/tan "$W/pins.json"
~~~

[XEON実行手順](priority-xeon.sh)では標準入力に `238/model.smv.gz` と `328/model.smv.gz` のみを含むtarを渡す．生成物とNuSMV，照会のSHAを照合する．実行時に表示された保存先の各番号の `request`，`solver.log`，`stats` を合計6ファイルのtar.gzとして `$W/priority-traces.tgz` に保存し，`python3 "$S/xeon_audit.py" "$W" priority` で照合できる．監査側は `$W/constraint` にビルドした実行物を置いた環境を想定している．
