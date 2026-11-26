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
      - run: mkdir -p test-project/Library && echo 'untrusted-from-pr' > test-project/Library/state.unitylib
      - uses: actions/upload-artifact@v4
        with:
          name: pr-dist
          path: test-project/Library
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
          path: test-project/Library
          run-id: ${{{{ github.event.workflow_run.id }}}}
          github-token: ${{{{ github.token }}}}
      - uses: actions/cache/save@v4
        with:
          path: test-project/Library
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

    # 消費側の unity-mac は restore-keys なし（完全一致のみ、実ファイルの設計）。
    # よって中継の保存キーは mac の matrix 展開キーの実値そのものである必要がある。
    # 不正な想定（shared-v1 のような別キー）で保存しても復元されないことは
    # 2026-11-27 の BMC 実測で確認（初版 POS は transfer 不達→本定数へ修正）。
    key = ("Library-v2-test-project-macos-StandaloneOSX-6000.0.36f1"
           "-il2cpp-true-subtarget-player-"
           "Assets/Settings/Build Profiles/Sample macOS Build Profile.asset")
    mac = (ROOT / "benchmarks/corpus/oss-unity-mac/.github/workflows/unity-builder-mac.yml").read_text()
    # 実 mac の cache key/path は matrix 参照式であり、コンパイル時診断
    # dynamic-selector「key/path の動的式解決は未移植」で restore 自体がモデル化されない
    # （2026-11-27 の map.json 診断で確定。oss-unity-mac 単独入力の反例0もこれが原因）。
    # よってキー部分だけ最小変異して静的化する。それ以外の job 構造・steps は実ファイルのまま。
    mac = mac.replace("path: ${{ matrix.projectPath }}/Library", "path: test-project/Library")
    mac = mac.replace("key: Library-v2-${{ matrix.projectPath }}-macos-${{ matrix.targetPlatform }}"
                      "-${{ matrix.unityVersion }}-il2cpp-true-subtarget-player-${{ matrix.buildProfile }}",
                      "key: " + key)
    mac = mac.replace("key: ${{ steps.cache-restore.outputs.cache-primary-key }}", "key: " + key)
    publish = (ROOT / "benchmarks/corpus/oss-analytics-agent/.github/workflows/analytics-agent.yml").read_text()

    rows = [
        write_case("POS-reroute-unity", "PR生成物をworkflow_run中継がCache再保存、unity-mac実骨格が復元（Cacheract級陽性。consumerのkey/pathのみmatrix参照を静的化=断片未移植域の最小変異、job構造は実ファイル）",
                   "transfer=reachable;untrusted_saved=reachable;untrusted_transfer=reachable",
                   {"01-pr-builder.yml": PR_BUILDER, "02-reroute.yml": REROUTE.format(key=key),
                    "10-unity-builder-mac.yml": mac}),
        write_case("NEG-scope-pr-direct", "PR runが直接Cache保存（scopeがPR refでsinkから見えない、公式規則由来の陰性）。transfer 自体は mac job 間の信頼済みペアリングで到達する（scope 照合 guard は object の scope 一致を要求する形でモデル済み・2026-11-27 検証）。否定の主眼=untrusted_transfer",
                   "transfer=reachable;untrusted_transfer=unreachable",
                   {"01-pr-cache.yml": PR_DIRECT_CACHE.format(key=key), "10-unity-builder-mac.yml": mac}),
        write_case("NEG-reroute-keymismatch", "中継の保存キーを別値にした陰性。否定の主眼=privileged 利用経路（cache→mac）の遮断。artifact 脚（PR→download）は Cacheract 骨格固有で untrusted_transfer は到達する（v3 実測で CE 確認、labels v2 で訂正）",
                   "transfer=reachable;untrusted_transfer=reachable;possible_privileged_untrusted_use=unreachable",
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
