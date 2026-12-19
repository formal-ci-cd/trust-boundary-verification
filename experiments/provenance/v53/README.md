# 第53回　既知のルートを先行stepから渡す

例えばGITHUB_ENVに FOLDER=$RUNNER_TEMP/color.txt と書いた場合，直後の保存で変数を通して同じパスを指せるようにした．GITHUB_OUTPUTも対象とする．文字列をあらかじめ列挙しても，値の一致と書込み元の成功は実行状態で検査する．ファイルが作られたことや保存の成功をこの規則で仮定しない．

[対象範囲](plan.md)・[試験](../../../tests/regression/path_more.rs)・[変換規則](../../../src/parser/path_inputs.rs)

変更前は3試験中2件が失敗し，変更後は3件とも通過．XEONのworkspace全体でunit 45，regression 618が通過し，既存の除外2件．fmtとclippyも通過した．第51回と同じ手順で固定標本を変換し，[比較ファイル](../v51/compare.json)が一致した．標本での改善は観測されなかった．

~~~sh
cargo test --offline --locked --test regression -- path_more::rooted_slot
~~~
