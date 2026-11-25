# 公開OSS workflow原本の静的評価

調査対象は公式Artifact／Cache Actionによる保存と取得である．入力は各コミットのYAML原本とし，workflowやその中のShell，Actionは実行しない．

| 種別 | 原本 | YAMLのSHA-256 |
| --- | --- | --- |
| Artifact | [datahub-project/analytics-agent の publish.yml](https://github.com/datahub-project/analytics-agent/blob/f305017b2d8857a8de366aa6999acd8861b26546/.github/workflows/publish.yml) | `c2dff8f7bb856fcb63ccdbce4015c9c6b20b20d6fb557607409be26cd4f4d229` |
| Cache（Windows） | [game-ci/unity-builder の build-tests-windows.yml](https://github.com/game-ci/unity-builder/blob/107e018f9df656df4d66d24cff5eb903171214e3/.github/workflows/build-tests-windows.yml) | `541dad30cd250347e486c5f1a27751a87c8e0af2c23c838c858170678af30108` |
| Cache（macOS） | [game-ci/unity-builder の build-tests-mac.yml](https://github.com/game-ci/unity-builder/blob/107e018f9df656df4d66d24cff5eb903171214e3/.github/workflows/build-tests-mac.yml) | `408b7e2409dc346d7e4d808d5df4d3457ebfc0522ede1e533e37f103bc08c5cf` |

## 原本の取得と再検査

リポジトリ直下から実行する．原本の取得後，変換と探索はネットワークを無効にした `model` コンテナ内で行う．

```sh
mkdir -p outputs/rust
case_dir=$(mktemp -d outputs/rust/oss.XXXXXX)
curl -fSs https://raw.githubusercontent.com/datahub-project/analytics-agent/f305017b2d8857a8de366aa6999acd8861b26546/.github/workflows/publish.yml \
  -o "$case_dir/analytics-agent.yml"
curl -fSs https://raw.githubusercontent.com/game-ci/unity-builder/107e018f9df656df4d66d24cff5eb903171214e3/.github/workflows/build-tests-windows.yml \
  -o "$case_dir/unity-builder.yml"
curl -fSs https://raw.githubusercontent.com/game-ci/unity-builder/107e018f9df656df4d66d24cff5eb903171214e3/.github/workflows/build-tests-mac.yml \
  -o "$case_dir/unity-builder-mac.yml"
shasum -a 256 "$case_dir"/*.yml
```

上表のハッシュと照合してから，以下を実行する．

```sh
docker compose build model
container_dir="/out/${case_dir##*/}"
for name in analytics-agent unity-builder unity-builder-mac; do
  host_dir="$case_dir/$name"
  mkdir -p "$host_dir"
  docker compose run --rm --user "$(id -u):$(id -g)" model \
    workflow-smv compile "$container_dir/$name.yml" \
    --output "$container_dir/$name/model.smv" > "$host_dir/compile.log" 2>&1 || continue
  docker compose run --rm --user "$(id -u):$(id -g)" model \
    workflow-smv verify "$container_dir/$name/model.smv" \
    --log "$container_dir/$name/check.log" --timeout 120 > "$host_dir/result.json"
done
```

`model.smv.map.json` で保存候補と診断を，`result.json` で初期状態・各性質・検査状態を確認する．`AG !transfer` がfalseのとき，有限モデル内で取得に到達した経路がある．

## 現時点の結果

| 原本 | モデル化できた範囲 | 残る不確実性 |
| --- | --- | --- |
| analytics-agent | 同じrunで名前付きArtifact `dist` の保存と取得をモデル化した．NuSMVで `transfer` と，`contents: write` を明示する `github-release` の取得step成功に到達した． | タグ制約，第三者Actionの効果，ディレクトリ内の未追跡メンバーが残るため `completed-with-unknown-coverage`． |
| unity-builder（Windows，1 run） | 15個のmatrix jobのうち13個で保存候補を生成した．復元より後にしか実行されない同じjob内の保存を除くと，入力内に復元候補は残らない．SMVは1,298,780から907,549バイトに縮小した． | 2個では `matrix.projectPath` のないpathが未解決．入力外の在庫，Cacheのversion同値性にも条件が残る．再検査も120秒で `timeout`．上限6 GiB，ピーク約4.11 GiB，OOM記録はゼロだった． |
| unity-builder（macOS，1 run） | 8個のmatrix jobのうち6個で保存候補を生成した． | 原本1 runの通常検査は120秒で `timeout`．入力外の在庫と，`matrix.projectPath` のない2個のpathが未確定． |
| unity-builder（macOS，2 run） | 同じSHAの原本を2回のpushとして入力した．NuSMVの有界探索で，先のrunのCache保存から，次のrunの同じmatrix構成でのexact hitに到達した．この反例は10遷移だった． | 取得後のローカルAction `./` の読取り，実リポジトリの既定write権限，version同値性，run間のconcurrency制御が未確定． |

macOS原本では，`Library`の復元先と，後続の`uses: ./`に渡す`projectPath`が同じmatrix要素を参照する．固定SHAのActionは，解決した`projectPath`をGameCI CLIに渡す．workflowに`cliVersion`指定がなく，Actionは既定の`latest`を使う．取得した`Library`のどのfileを読むかは未確定である．[Actionのエントリポイント](https://github.com/game-ci/unity-builder/blob/107e018f9df656df4d66d24cff5eb903171214e3/src/index.ts) [CLI引数の組立て](https://github.com/game-ci/unity-builder/blob/107e018f9df656df4d66d24cff5eb903171214e3/src/build-args.ts)

公開run `43752898202`の8件の`Run ./`は，2026-11-15の19:34:50〜20:26:00 UTCに実行された．この時間帯は`v0.1.75`の公開後，`v0.1.76`の公開（同日22:19:25 UTC）前に当たる．Actionは`latest`をGitHub Releasesのタグへ解決してから取得するため，`v0.1.75`が当時の候補となる．実行ログの取得はHTTP 403で，実際に使用したタグは確定できていない．[公開ジョブ記録](https://api.github.com/repos/game-ci/unity-builder/actions/runs/43752898202/jobs) [CLIリリース](https://github.com/game-ci/cli/releases) [版の解決処理](https://github.com/game-ci/unity-builder/blob/107e018f9df656df4d66d24cff5eb903171214e3/src/download-cli.ts)

候補版`v0.1.75`（`70b81773dd8e49537991389b7bd90b8fa89ccef1`）では，macOSのビルドスクリプトが同じプロジェクトのパスをUnityエディタの`-projectPath`へ渡す．このソースで確認できたのはプロジェクトの受渡しまでで，復元した`Library`内の個々の読取りはモデル上も未確定とする．[候補版のmacOSビルドスクリプト](https://github.com/game-ci/cli/blob/70b81773dd8e49537991389b7bd90b8fa89ccef1/dist/platforms/mac/steps/build.sh)

Windows原本の別計測では，NuSMVを詳細出力付きで30秒動かした．モデル構築は終了し，停止時の最終段階は遷移の全域性とデッドロックの検査だった．

analytics-agentで取得jobを指定して再検査する場合は，SMVのコピーへ `CTLSPEC NAME release_job_download := AG !(outcome_j1_s1 = v73756363657373);` を追加する．`j1` は `github-release`，`s1` はその取得step，`v73756363657373` は `success` に対応する．`model.smv.map.json` の `ir.jobs` で番号を照合できる．

### macOS原本を2回のpushとして検査する

```sh
pair=unity-builder-mac-two-runs
mkdir "$case_dir/$pair"
cat > "$case_dir/$pair/scenario.json" <<'EOF'
{
  "operation_outcome": true,
  "runs": [
    {"run":"run0","event":"push","base_branch":"main","head_branch":"main","default_branch":"main"},
    {"run":"run1","event":"push","base_branch":"main","head_branch":"main","default_branch":"main","workflow_present":true}
  ]
}
EOF
docker compose run --rm --user "$(id -u):$(id -g)" model \
  workflow-smv compile "$container_dir/unity-builder-mac.yml" "$container_dir/unity-builder-mac.yml" \
  --scenario "$container_dir/$pair/scenario.json" --output "$container_dir/$pair/model.smv"
sed '/^CTLSPEC /d' "$case_dir/$pair/model.smv" > "$case_dir/$pair/transfer-probe.smv"
printf '\nINVARSPEC !transfer;\n' >> "$case_dir/$pair/transfer-probe.smv"
cat > "$case_dir/$pair/transfer-probe.nusmv" <<EOF
set verbose_level 1
read_model -i $container_dir/$pair/transfer-probe.smv
go_bmc
bmc_pick_state -r
check_invar_bmc_inc -a zigzag -k 24
quit
EOF
docker compose run --rm --user "$(id -u):$(id -g)" model \
  timeout -k 5 90 NuSMV -source "$container_dir/$pair/transfer-probe.nusmv" \
  > "$case_dir/$pair/transfer-probe.log" 2>&1
```

`INVARSPEC !transfer` の反例を取得の到達証拠に使う．上限24遷移で反例が出なかった場合は，この手順から不達を結論づけない．
