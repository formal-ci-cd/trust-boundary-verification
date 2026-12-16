# 第4回の実験手順

リポジトリ直下で実行．原本のYAML，シェル，Actionの本体を実行する必要はない．Python 3.11以降，Ruby（Psych），Rust，NuSMV 2.7.0を使用．

## 合成入力だけで再検査

```sh
export PYTHONDONTWRITEBYTECODE=1
S=experiments/provenance/v4
D=$(mktemp -d)
export CARGO_TARGET_DIR="$D/target"
cargo build --offline --locked
B="$CARGO_TARGET_DIR/debug/workflow-smv"
sh "$S/reproduce.sh" "$B" "$D/examples"
sh experiments/provenance/v3/reproduce-product.sh "$B"
python3 tools/check_official_scope.py
cargo test --offline --locked --workspace -- --test-threads=4
```

初めてビルドするときに依存関係のキャッシュがない場合はCargoのoffline指定を外す．各実行先は新規ディレクトリ．小例は90秒で打ち切り，回答欠落時は照合を失敗させる．前回の変換器は0e4d55b，一巡目は6528d7dを別ディレクトリでビルドして使用する．同じ入力に対して次のように差を診断する．

```sh
python3 "$S/probe.py" "$BASE" "$D/examples/fixtures" "$D/original" bdd
python3 "$S/probe.py" "$BASE" "$D/examples/fixtures" "$D/baseline" bdd placement
python3 "$S/audit.py" "$D/examples/fixtures" "$D/original" "$D/baseline" "$D/examples/bdd" "$D/examples/sat"
python3 "$S/layout.py" "$FIRST" "$D/examples/layout" "$D/old-layout" bdd
```

## 原本の照合

metadata.jsonの各referenceをAction名と版に分け，revisionを固定した公式GitHubリポジトリのaction.ymlを読む．原本はROOTの下にrepo名／commit／リポジトリ内の相対位置の順に置く．例としてactions/cache/restoreならcache／commit／restore/action.yml．契約比較にはsource側・basis側ともにsrc以下のTypeScript，package.json，action.ymlが必要．上流は実行しない．

```sh
python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(json.dumps({k:v["revision"] for k,v in d.items()}))' "$S/metadata.json" > "$D/refs.json"
ruby "$S/metadata.rb" "$D/refs.json" "$ROOT" > "$D/meta.json"
cmp "$D/meta.json" "$S/metadata.json"
python3 "$S/contracts.py" "$ROOT"
```

## 固定標本が手元にある場合

第3回のアーカイブが必要．[入力の準備](../reproduce.md)と[v3](../v3/README.md)を参照．主YAMLのSHA，補助YAMLのSHA，旧変換器の出力の一致を要求し，異なれば集計を中断する．コンパイルの時間制限はない．1出力ファイル512MiBの上限，job数上限の拡張とCacheの符号化はv3の各入力の設定を引き継いだ．

```sh
ruby "$S/structure.rb" > "$D/sites.jsonl"
ruby "$S/facets.rb" "$D/sites.jsonl" > "$D/facets.jsonl"
python3 "$S/cohort.py" "$BASE" "$FIRST" "$D/sites.jsonl" "$D/full"
python3 "$S/cohort.py" "$BASE" "$B" "$D/sites.jsonl" "$D/final"
python3 "$S/steps.py" "$B" "$D/final" "$D/facets.jsonl" "$S/metadata.json" "$D/final/measured.jsonl"
python3 "$S/summary.py" "$D/final" "$D/structure.json" "$D/steps.html"
cmp "$S/structure.json" "$D/structure.json"
python3 "$S/gaps.py" "$B" "$D/final"
python3 "$S/delta.py" "$D/full" "$D/final" "$D/delta"
python3 "$S/controls.py" "$B" "$D/check2"
```

## XEONの検査

各群のinput.tar.gzは連番のSMV，照会，順番，SHA256SUMSだけを含む．実行機の作業ディレクトリにはxeon.sh，固定したNuSMVディレクトリと既存のDockerイメージが必要．生成時に出力した件数とSHA256SUMSのdigestを与える．下は1群分の例．

```sh
COUNT=117 PIN=d3f8e137212d1d425fcfc16f8443c3be296dd5ec72be827e7f5baf8a6af23f11 LIMIT=600 MEMORY=55g CPUS=6 PARALLEL=5 sh xeon.sh < input.tar.gz
```

fullのsave，object，memberは各600秒．deltaの同3群は各300秒（24g，5 CPU，7並列）．上限は1モデルあたり，メモリは群の上限．観測値ではない．生成元のSHAが一致したtraces.tgzをそれぞれD/xeon/{群}.tgz，D/xeon/delta/{群}.tgzへ置く．結果の再利用は計装後のSMV全体，照会，入力番号が一致したものだけ．強い不変条件の証明が終了した後で成立性の検査が時間切れになった場合，完了の区切りがある先の回答だけを残す．

```sh
python3 "$S/inspect_results.py" "$D/full" "$D/xeon"
python3 "$S/delta.py" "$D/full" "$D/final" "$D/delta" "$D/xeon"
python3 "$S/decompose.py" "$D"
python3 "$S/retry.py" prepare "$D" save
python3 "$S/retry.py" prepare "$D" member
```

再試行群はD/extra/save（深さ32，230秒，56g，7 CPU，7並列）とD/extra/member（保存物と個別ファイルをまとめて深さ64，210秒，95g，14 CPU，14並列）．後者は個別ファイル側の番号に1000を足している．同じ手順で実行し，各ディレクトリへtraces.tgzを配置する．時間切れの箇所は環境により変わるため，対象は実際の未決集合から生成する．

```sh
python3 "$S/evidence.py" "$D" "$D/verification.json"
```

一括検査で初期化すら完了しなかった最大入力は別途構造照合を行い，深さ64の再試行から除いた．追加の時刻，ログのハッシュ，タイムアウトの分布は再現の一致条件にしない．公開物は方法と集計のみのため，過去の非公開ログの正否を第三者がそのまま監査できる形にはなっていない．
