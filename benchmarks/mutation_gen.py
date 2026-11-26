#!/usr/bin/env python3
"""実在 workflow を骨格にした、ラベル付き変異コーパスを生成する（v2）.

ラベルの出典: GitHub 公式 Cache 共有規則（現在branchまたはdefault branchの復元可）
https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching#restrictions-for-accessing-a-cache
により、PR run が保存した Cache は PR ref の scope に入り、default branch の run からは復元できない。
陽性は「PR 生成物を workflow_run 経由で base 側が読み、Cache として再保存 → 実在 sink が復元」の
公開済み実攻撃パターン（Cacheract 級）を骨格注入する。
"""
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "benchmarks" / "corpus-mut"

PR_BUILDER = """name: PR Builder
on:
  pull_request:
    branches: [main]
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo 'untrusted-from-pr' > dist.tar
      - uses: actions/upload-artifact@v4
        with:
          name: pr-dist
          path: dist.tar
"""

REROUTE = """name: Cache Reroute
on:
  workflow_run:
    workflows: [PR Builder]
    types: [completed]
permissions:
  actions: read
  contents: read
jobs:
  reroute:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: pr-dist
          run-id: ${{{{ github.event.workflow_run.id }}}}
          github-token: ${{{{ github.token }}}}
      - uses: actions/cache/save@v4
        with:
          path: dist.tar
          key: {key}
"""

TRUSTED_BUILDER = PR_BUILDER.replace("pull_request:", "push:")

PR_DIRECT_CACHE = """name: PR Cache Builder
on:
  pull_request:
    branches: [main]
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - run: echo 'untrusted-deps' > cache-payload.txt
      - uses: actions/cache/save@v4
        with:
          path: cache-payload.txt
          key: {key}
"""


def write_case(cid, desc, expected, files):
    d = OUT / cid / ".github" / "workflows"
    d.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (d / name).write_text(content)
    return (cid, desc, expected)


def main():
    OUT.mkdir(exist_ok=True)
    for old in OUT.iterdir():
        if old.is_dir():
            shutil.rmtree(old)

    key = "unity-cache-shared-v1"
    mac = (ROOT / "benchmarks/corpus/oss-unity-mac/.github/workflows/unity-builder-mac.yml").read_text()
    publish = (ROOT / "benchmarks/corpus/oss-analytics-agent/.github/workflows/analytics-agent.yml").read_text()

    rows = [
        write_case("POS-reroute-unity", "PR生成物をworkflow_run中継がCache再保存、実unity-macが復元（Cacheract級陽性）",
                   "transfer=reachable;untrusted_saved=reachable;untrusted_transfer=reachable",
                   {"01-pr-builder.yml": PR_BUILDER, "02-reroute.yml": REROUTE.format(key=key),
                    "10-unity-builder-mac.yml": mac}),
        write_case("NEG-scope-pr-direct", "PR runが直接Cache保存（scopeがPR refでsinkから見えない、公式規則由来の陰性）",
                   "transfer=unreachable",
                   {"01-pr-cache.yml": PR_DIRECT_CACHE.format(key=key), "10-unity-builder-mac.yml": mac}),
        write_case("NEG-reroute-keymismatch", "中継の保存キーを別値にした陰性",
                   "transfer=reachable;untrusted_transfer=unreachable",
                   {"01-pr-builder.yml": PR_BUILDER, "02-reroute.yml": REROUTE.format(key=key + "-other"),
                    "10-unity-builder-mac.yml": mac}),
        write_case("NEG-trusted-source", "発火をpushにした実質同一構造（信頼由来の保存）",
                   "transfer=reachable;untrusted_saved=unreachable",
                   {"01-push-builder.yml": TRUSTED_BUILDER, "02-reroute.yml": REROUTE.format(key=key),
                    "10-unity-builder-mac.yml": mac}),
        write_case("BASE-publish-alone", "実publish.yml単独（入力内に未信頼のdist保存元なし）",
                   "untrusted_transfer=unreachable",
                   {"publish.yml": publish}),
    ]

    with (ROOT / "benchmarks/results/mutation_labels.tsv").open("w") as f:
        f.write("case\tdescription\texpected\n")
        for cid, desc, exp in rows:
            f.write(f"{cid}\t{desc}\t{exp}\n")
    print(f"生成: {len(rows)} 構成 → {OUT}")
    for r in rows:
        print(" -", r[0])


if __name__ == "__main__":
    main()
