# 公開OSS workflow原本の静的評価

調査対象は公式Artifact／Cache Actionによる保存と取得である．入力は各コミットのYAML原本とし，workflowやその中のShell，Actionは実行しない．

| 種別 | 原本 | YAMLのSHA-256 |
| --- | --- | --- |
| Artifact | [datahub-project/analytics-agent の publish.yml](https://github.com/datahub-project/analytics-agent/blob/f305017b2d8857a8de366aa6999acd8861b26546/.github/workflows/publish.yml) | `c2dff8f7bb856fcb63ccdbce4015c9c6b20b20d6fb557607409be26cd4f4d229` |
| Cache | [game-ci/unity-builder の build-tests-windows.yml](https://github.com/game-ci/unity-builder/blob/107e018f9df656df4d66d24cff5eb903171214e3/.github/workflows/build-tests-windows.yml) | `541dad30cd250347e486c5f1a27751a87c8e0af2c23c838c858170678af30108` |

## 原本の取得と再検査

リポジトリ直下から実行する．原本の取得後，変換と探索はネットワークを無効にした `model` コンテナ内で行う．

```sh
mkdir -p outputs/rust
case_dir=$(mktemp -d outputs/rust/oss.XXXXXX)
curl -fSs https://raw.githubusercontent.com/datahub-project/analytics-agent/f305017b2d8857a8de366aa6999acd8861b26546/.github/workflows/publish.yml \
  -o "$case_dir/analytics-agent.yml"
curl -fSs https://raw.githubusercontent.com/game-ci/unity-builder/107e018f9df656df4d66d24cff5eb903171214e3/.github/workflows/build-tests-windows.yml \
  -o "$case_dir/unity-builder.yml"
shasum -a 256 "$case_dir"/*.yml
```

上表のハッシュと照合してから，以下を実行する．

```sh
docker compose build model
for name in analytics-agent unity-builder; do
  host_dir="$case_dir/$name"
  container_dir="/out/${case_dir##*/}"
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
| unity-builder | 15個のmatrix jobのうち13個で，単体の `cache/restore` と `cache/save` が同じ主キーを使う保存候補を生成した． | 2個では `matrix.projectPath` のないpathが未解決．入力外の在庫とCacheのversion同値性にも条件が残る．検査は120秒で `timeout`．上限6 GiBに対しメモリのピークは約3.62 GiBで，cgroupのOOM記録はゼロだった． |

analytics-agentで取得jobを指定して再検査する場合は，SMVのコピーへ `CTLSPEC NAME release_job_download := AG !(outcome_j1_s1 = v73756363657373);` を追加する．`j1` は `github-release`，`s1` はその取得step，`v73756363657373` は `success` に対応する．`model.smv.map.json` の `ir.jobs` で番号を照合できる．
