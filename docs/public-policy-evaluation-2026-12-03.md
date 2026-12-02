# 公開repository条件での200件評価

公開OSSの評価へ，非公開repository向けのfork write token設定を混ぜないようにしました．既存200リポジトリの公開範囲を確認し，比較用100件と検出候補100件をXeonで評価しました．**全入力に未知範囲が残っています．到達・不達は生成した有限モデルに対する結果であり，危険・安全の正解ラベルではありません．**

## 権限条件の修正

公式資料では，fork PRへwrite tokenを渡す設定は非公開repository向けです．公開fork PR，同一repository内のPR，`pull_request_target`，後続の`workflow_run`を区別する必要があります．根拠は[repository設定の公式資料](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-your-repository/managing-github-actions-settings-for-a-repository#enabling-workflows-for-forks-of-private-repositories)と，[private/internalを扱うEnterpriseの公式資料](https://docs.github.com/en/enterprise-cloud@latest/admin/enforcing-policies/enforcing-policies-for-github-actions-in-your-enterprise#fork-pull-request-workflows-in-private-repositories)です．

`compile --repository-visibility public|private|internal`と，同名のscenarioフィールドを追加しました．publicなら`send_write_tokens=false`を制約し，trueとの併用をエラーにします．他のイベントを一律にreadへ変更する処理ではありません．private/internalと未指定時の従来の動作を維持し，指定した公開範囲は対応表にも保存します．コンパイラはネットワークへ接続しません．

単体16件・回帰158件，計174テストがXeonのネットワーク無効Dockerで成功しました．整形と全targetのClippyも通過しました．追加4件では，公開fork PRの制限，同一repository PRとpull_request_targetのwrite維持，workflow_runによるArtifact利用の到達，不正値とJSON/CLIの競合を確認しました．

## 入力と実行条件

2026-12-03 01:49 JSTのGitHub API観測では，既存200件すべてがpublicで，archivedは0件でした．これは現在の観測です．過去の実行時の公開範囲やrepository既定権限を確認した結果ではありません．候補群で元commitが不明な記録を，現在metadataで補ったことにもしていません．

| 群 | repository数 | 入力 | 起点・権限条件 |
| --- | ---: | --- | --- |
| 比較用 | 100 | 固定commitの全531 YAML | 起点は最初の入力の宣言イベント内で探索します．forkと既定writeは未固定です． |
| 候補 | 100 | 現行226シナリオ | 起点はfork PRです．既定writeは収集時の仮定を保持します．他のrun条件に未固定値があります． |

両群とも公開範囲をpublic，fork write token提供をfalse，現行Cacheポリシーに固定しました．job数と追加メモリ制限は設けていません．コンパイルは各180秒，BMC（有界モデル検査）は深さ24・各15秒です．深さ24で反例が見つからなかっただけなら未決です．NuSMVが不変条件を証明し，初期集合が非空と確認できた場合だけ不達を採用します．入力workflowは実行していません．

評価処理は`experiments/recheck_risk100.py`へ共通化しました．`--cohort sample`では候補群用のPR条件を追加しません．外部再利用workflowは`--workflow-sources`で，保存済み原本5件をhash検査して渡しました．mutableな参照には，元の実行SHAが不明という注記を保持します．候補群実行後に比較用群と外部原本の入力処理を追加したため，実行時の評価器原本とhashは群ごとに保存しています．

## 実行状態

| 群 | 変換失敗 | 検査プロセス正常終了 | 検査時間切れ | 検査エラー |
| --- | ---: | ---: | ---: | ---: |
| 比較用100実行 | 7 | 70 | 23 | 0 |
| 候補226実行 | 0 | 184 | 42 | 0 |

正常終了は7性質すべての判定を意味しません．初期集合の非空性を確認できたのは，比較用の変換成功93実行中90実行，候補226実行中224実行です．確認できない結果は未決へ残しました．実行中の資源確認では187 GiBのRAMのうち約149 GiBが利用可能で，swap使用は0でした．メモリ不足が原因とは判定していません．

比較用の変換失敗7件のうち6件はmatrix生成Shellの有限候補を確定できない構成です．該当repositoryはboozook/playdate，paketo-buildpacks/samples，arrayfire/arrayfire，balena-os/balena-engine，citusdata/citus，couchbase/couchbase-net-clientです．残るardatan/whatwg-nodeは`tests.yml`に`run`も`uses`もないstepがあります．入力を補正して受理する処理は加えていません．

予備評価の外部原本不足3件は，保存済み原本を渡した最終評価で解消しました．その先で別の非対応箇所が見つかった例もあります．予備評価を最終的な件数や原因へ混ぜていません．

## repository単位の結果

候補群は，同じrepositoryの少なくとも1シナリオで到達すれば到達，全シナリオで不達が証明されれば不達，それ以外を未決とします．各行の分母は100リポジトリです．明示利用は対応する読取り・内容や制御への利用，利用の可能性は未知処理による読取りも含みます．

| 群 | 命題 | 到達 | 不達 | 未決 |
| --- | --- | ---: | ---: | ---: |
| 比較用 | 未信頼な保存物の取得 | 8 | 65 | 27 |
| 比較用 | 権限付きjobによる取得 | 5 | 67 | 28 |
| 比較用 | 権限付きjobによる明示利用 | 0 | 81 | 19 |
| 比較用 | 権限付きjobでの利用の可能性 | 5 | 50 | 45 |
| 候補 | 未信頼な保存物の取得 | 95 | 1 | 4 |
| 候補 | 権限付きjobによる取得 | 14 | 44 | 42 |
| 候補 | 権限付きjobによる明示利用 | 0 | 97 | 3 |
| 候補 | 権限付きjobでの利用の可能性 | 14 | 42 | 44 |

この表から「14件が侵害可能」とは言えません．例えば，保存済み`muzam1l/pnext`のconsumer YAMLには，取得したMarkdownを`fs.readFileSync`で読み，PRコメント本文に使う処理があります．内容の利用と任意コード実行・侵害成立は別の命題です．このJavaScriptの読取りはまだ明示利用契約に含まれないため，今回の明示利用0件は，実際に利用していない証明でもありません．

旧`send_write_tokens=true`側の結果は削除しませんが，今回確認した公開OSSの実設定として採用しません．非公開repository等の別条件の実験として分けます．短い時間制限による小さな件数の増減も，検出性能の向上とは断定しません．独立した正解ラベルなしに他ツールへの再現率の優位性を算出しません．

## 既存68構成との互換性

既存の固定68構成を，同じコンパイラでXeon上に再生成し，NuSMVで再検査しました．68構成すべてで，従来の状態区分と性質ごとの到達・不達が一致しました．過去結果の転記だけではありません．ただし，この68構成の入力には公開範囲を追加せず，元のscenario条件を保持した互換性検査です．公開条件での200件評価と分けています．

## 証拠と再現

ローカルの証拠は`outputs/public-policy-2026-12-03/`，Xeonは`/tmp/tbv-setup.6rwlAU/`です．現在metadata，公式資料の固定原本，入力hash，群ごとの評価器・バイナリ・NuSMVのhash，モデル，対応表，ログを保持しています．候補群は`public-policy-recheck/`，比較用群は`public-policy-sample-final/`，旧68構成は`public-policy-fixed68/`が最終結果です．

最終コンパイラのSHA-256は`5da2561dce44ecea3b6f5296c09ec09859dd19fad63320d7571be947885aa8d7`，NuSMVは`c143451cad43bf3e4fe5ec35faa4436bbc189e844a24fafb1cac96cdcd70d332`です．入力・モデル・ログ・検証済み原本・バイナリを含む`public-policy-evidence.tar.gz`のSHA-256は`0f4c808c5471ccc7838e595256c12aaa35752cf4dc072bfcf00fbcd6f2ae48a1`です．公式資料は`github/docs`のcommit`25e3666845c5e8b5958c3cce76acc0d72e48bd6c`で別途固定しています．

既存の`outputs/oss100-compare-2026-12-01/OSS200比較まとめ.xlsx`には「公開条件200」「公開条件326実行」を追加しました．旧3シートの値・書式・リンク・固定枠を保持し，危険性は未判定のままです．到達・不達・未決は別の表示とし，集約式を元JSONの独立集計と照合しました．Excel本体での開閉確認は行っていません．

```sh
python3 experiments/recheck_risk100.py DATASET OUTPUT \
  --compiler /path/to/workflow-smv --nusmv /path/to/NuSMV \
  --repository-visibility public --workers 4 --seconds 15 --depth 24
```

比較用群では`--cohort sample`と，必要に応じて`--workflow-sources external-sources.json`を追加します．OUTPUTには未使用のdirectoryを指定します．危険性の確認は[独立した評価ラベルの手順](evaluation-labeling-protocol.md)に沿って行う必要があります．
