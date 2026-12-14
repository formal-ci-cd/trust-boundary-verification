# 12時間評価の実行と解釈

[事前条件](xeon-plan.md) ／ [初回の比較](README.md) ／ [計測](xeon.py) ／ [照合](validate_xeon.py)

**[12時間評価の最終結果](xeon-results.md) ／ [20入力の計測値と回答](xeon-results.csv)**　2026年12月14日 08:51 JST 終了．

後続の[安全性2項目に絞った試行と10月の評価との照合](../../../stage4/october/README.md)は，別の実験として記録する．

## 進行状況を確認する

**2026年12月13日20時51分（日本時間）から，参照先は `wide/long`．** 初回の完了済み10件は結果をコピーし，進行中だった2件を含む未完了10件を一斉に開始した．各入力の12時間は新しいNuSMVの開始から数える．初回の `long` は切替時点の記録として残す．実行中だった2件の部分結果は採用しない．

開始に使用したMacのリポジトリ直下で実行する．SSHを閉じてもXEON側で継続する．Dockerデーモンまたはホストの停止をまたぐ再開は行わない．

~~~bash
e=experiments/public-cases/registry/evaluation
ssh Olab-XEON 'cd tbv-xeon-20261213-e9398d5/run01 && python3 - wide/long' < "$e/progress.py"
~~~

出力はCSV．途中の「未完了」は進捗ファイルの最終観測で，異常停止した場合も残る．稼働の確認と終了後の照合はXEON上で以下を使う．

~~~bash
cd ~/tbv-xeon-20261213-e9398d5/run01
bash launcher/fanout.sh status
# 並列実行のコンテナ終了後
bash launcher/fanout.sh verify
~~~

## 変更した変換規則

1. [v6の実装](https://github.com/dawidd6/action-download-artifact/blob/v6/main.js)と[入力](https://github.com/dawidd6/action-download-artifact/blob/v6/action.yml)で確認した，同一リポジトリ・明示した上流run・固定名・直接展開の部分集合に限ってDownloadに変換する．既定tokenも取得の認証条件に含める．未対応オプション，別repoの検索，未知の版は既存の未対応操作へ戻す．可変タグ，複数の同名候補，実行時の完全性は未確定．
2. [レビューイベント](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request_review)の活動種別，forkとwriteの制限，PR用Cacheスコープを扱う．forkのレビューに伴う生成にはPRが影響し得ると仮定する．レビュー実施者，承認，外部コードやpayloadの完全な意味は未確認．
3. 一部の固定名のファイル操作を[観測候補](../../../../src/parser/observations.rs)として追加．不透明処理の従来の効果を残す．直接のファイル名を含む書込み候補は通常ファイルと仮定し，Opaqueの書込み選択自体は固定しない．読取り候補は実行，候補の選択，読取りの可能性，その時点の存在・共有・未信頼を合わせて観測する．権限条件も同じ時点で検査する．明示利用へ格上げしない．
4. 展開先のうちワークスペース外の `../<固定接頭辞>${{ github.run_id }}` は各jobの分離された抽象領域に写す．観測候補限定で対応する作業ディレクトリを結び付ける．自由な親参照や任意の式を受け付けない．
5. 別run取得の明示権限がモデル内で不足する場合に診断を出す．[Artifact APIの取得条件](https://docs.github.com/en/rest/actions/artifacts#download-an-artifact)を参考とし，実際の認可結果を推定しない．外部履歴不足も別途診断する．

候補は文字列パターンによる近似．コメント，分岐，別名の再代入，実行環境の差，ファイル種別の違いで過不足が生じ得る．補助照会の追加は初回測定後である．入力外のファイルやアーカイブの追加メンバー，制御値の検証通過，実際の侵害を断定しない．

## 実行条件

- Macの初回版に合わせて[公式Linux配布物](https://nusmv.fbk.eu/downloads.html)のNuSMV 2.7.0を使用．配布アーカイブのSHA-256は `880ad2f8d99e80bbd1e9d14771ef58409486342402041d43b0a87055d40d2d05`．XEONでビルドした検証用コンパイラを固定し，8秒の試走と本番で共有する．YAMLと外部Actionは実行しない．
- [初回の起動スクリプト](xeon.sh)は専用作業先で `source/`，`packet/`，`NuSMV-2.7.0-linux64/` を用意した後，build，short，短時間検査完了後にlongの順で使う．初回はネットワークなしのDocker 2本，各2 CPU・24 GiB．切替後は[並列起動スクリプト](fanout.sh)でネットワークなしのDocker 1本，全体144 GiB，CPU割当上限なし．[配分処理](fanout.py)は旧出力を読取り専用で参照し，未完了入力ごとに1プロセスを同時起動する．slot番号は初回との照合用．マシン負荷と割当が異なるため実行時間を単純比較しない．
- コンパイル時間は別計測．NuSMVは工程をまとめて1プロセスとし，上限は性質の数によらず1入力43,200秒．初回とは工程分割と実行環境が異なるため時間を直接比較しない．公開修正では標準7照会と候補ごとの権限付き照会を行い，比較用標本は初期状態と遷移全域性まで．
- 各入力の `run.json` に結果，`telemetry.jsonl` に定期記録，`nusmv.log` に生ログ，`request.txt` に照会を保存する．瞬時RSSとプロセスのVmHWMを監視し，観測最大KiBとwait4の終了時最大RSSを別記する．短い処理は観測間隔を下回り得る．前段の測定試験では終了時統計に共通の下限が見られたため，ハッシュ処理を逐次化し，統計を再測定した．
- 状態数上限はVARとFROZENVARの宣言領域の直積でIVARを除く．到達状態数はNuSMVが表示した概数．BDDは観測時点のノード割当数．検証終了後の計数だけが時間切れなら，回答と計数の状態を分ける．未到達，未計測，未表現は区別する．

旧 `check.py` は30秒測定を再現するため残した．旧版の再試行コマンドは今回の実験に使用しない．
