# 第226回　needsで参照した先行jobの結果を実際の状態に結び付ける

第224回の12，13は復元の真偽が設計値に一致しても，needs.prepare.resultの等値比較が未対応の固定真偽変数だった．特に13の陽性は「先行jobが失敗した」ことを実際に判定した証拠にならない．

## 公式記述と今回の限定

[GitHubのneedsコンテキスト](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#needs-context)は直接依存のjobについてsuccess，failure，skipped，cancelledの結果を提供する．[状態判定関数](https://docs.github.com/en/actions/reference/workflows-and-actions/expressions#status-check-functions)を含まない条件には既定の成功判定が加わる．

対象は同じrun内の単一の直接の依存先をドット記法で指定する場合．結果は実行時の終端位置に対応付ける．複数matrixの結果の合成，間接依存や入力に存在しない参照の結果は仮定しない．取消しは，先行jobだけが開始前に取り消されるモデル上の条件を指定する．実サービスでこの操作が可能と主張しない．

## 固定する予測と比較

1. prepareを通常成功，衝突を許容，衝突で失敗，初めからスキップ，先行のみ取消しの5設定にする．packはprepareに直接依存し，bundleを1回だけ保存する．後のworkflowは結論にかかわらず受信する．他の操作は成功，候補があれば必ず取得．
2. 4つの結果文字列ごとに，packのjob条件として既定成功条件付き，always付き，左右反転と大文字化，不等号の4種．さらにjobはalwaysで，packの中のstep条件として既定とalways付きの2種．stepの既定の成功は現在のjob内で判定する．
3. 各設定で想定した先行結果が到達可能か，保存，復元，権限付き復元，復元なしの終了をそれぞれ検査する．先行結果が到達しなければ未確認．復元可能37，不達83を予測し，別の経路で復元なしも成立するかを見落とさない．
4. 初回と修正後で同じ組合せを比較する．120設定は入力ファイルと制約の組．一致と未対応診断の残存を別に数える．計画のSHA-256は `7a1871a3cd7712dc18d6e7a3580bfe1a3c16a927b77e8dd4ae7bf3265049fbcb`．
