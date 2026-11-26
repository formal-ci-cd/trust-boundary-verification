# 比較対象ツールによる基準計測

ZizmorとCodeQLのactionsクエリを、この研究の検証器と同じ入力へ走らせる。目的は「危険経路として報告する意味」の異なる3つの判定を、同じ構成ごとに並べて見ることである。

## ツールと実行環境

| ツール | 版 | 実行方法 |
|---|---|---|
| Zizmor | 1.33.1 | `.tools/bin/zizmor`（GitHub Releasesの aarch64-apple-darwin バイナリ。ghcr.ioは匿名pull不可だった） |
| CodeQL CLI | 2.27.6 | `codeql-linux-arm64` バンドルを arm64 コンテナ `tbv-codeql:local` で原生実行 |
| codeql/actions-queries | --download で取得（18クエリ実行） | クエリパッケージは `.tools/codeql-home` に保存 |

## 実行

```sh
docker build --platform linux/arm64 -f benchmarks/Dockerfile.codeql -t tbv-codeql:local benchmarks/
bash benchmarks/run_baselines.sh            # corpus全体
bash benchmarks/run_baselines.sh oss-unity-mac   # 構成を絞る
python3 benchmarks/summarize.py             # results/summary.md へ集計
```

`.tools/`（ツール本体・クエリ保存）はgit対象外。結果は `benchmarks/results/` に置く。CodeQLのライセンスは公開リポジトリの解析用途の範囲で使う。

## corpus（2026-11-27 時点）

| 構成id | 入力 | 期待（この研究の性質） |
|---|---|---|
| cache-positive | examples/producer.yml consumer.yml download-only.yml | PR由来の内容がCacheを渡りwrite権限jobへ到達する陽性fixture |
| artifact-positive | examples/artifact-producer.yml artifact-consumer.yml | Artifact同名再取得の経路。陽性fixture |
| artifact-safe | examples/artifact-safe-consumer.yml | 取得のみで利用しない陰性fixture |
| boundary-full / boundary-download-only | examples/boundary-*.yml | 境界のあり／取得のみ |
| oss-analytics-agent | datahub-project/analytics-agent publish.yml（YAML SHA-256 c2dff8f7…） | 実世界の1例。transfer reachable、未信頼転送はモデル上不達、coverage不明 |
| oss-unity-windows | game-ci/unity-builder build-tests-windows.yml（SHA 541dad30…） | 実世界の1例。transfer証明済み不達（BMC帰納）、残りはCTL検証中 |
| oss-unity-mac | game-ci/unity-builder build-tests-mac.yml（SHA 408b7e24…） | 実世界の1例。2 pushで保存→exact hit到達（陽性経路あり） |

## 現時点の観察（summary.md から）

1. examplesの5構成（自作fixture）では、CodeQLのcache-poisoning系・artifact-poisoning系クエリは**いずれも検出ゼロ**。Zizmorは dangerous-triggers・unpinned-uses を報告するが、これらは保存→特権利用の経路判定ではない
2. analytics-agentでZizmorは cache-poisoning [High]×3 を報告。この研究のモデル検査では未信頼転送は不達で、**報告している危険の定義が異なる**（ZizmorはPRトリガー下のCache保存・キー内容のパターン、本研究は由来的到達可能性）。不一致の判定は、GHSA等の正解付きコーパスでの追試が必要
3. CodeQLが実世界の3 workflowで報告したのは actions/missing-workflow-permissions のみ。cache-poisoning系3クエリ（DirectCache・PoisonableStep・CodeInjection）は該当ゼロ
