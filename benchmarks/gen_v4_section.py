#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""変異コーパス v4 節（benchmarks/results/summary.md 末尾）の実データ再現生成。

入力（読取専用）:
  - outputs/rust/ours-bmc-v4bypass/results.json  … 本検証器列（configs[<id>].props の verdict / k）
  - benchmarks/results/zizmor/<id>.json         … Zizmor 列（ident + severity 別件数）
  - benchmarks/results/codeql/<id>.sarif        … CodeQL 列（results[].ruleId 件数）

使い方:
  python3 benchmarks/gen_v4_section.py            # 節全体の Markdown を stdout へ
  python3 benchmarks/gen_v4_section.py --check    # summary.md の該当節と差分比較（一致→exit 0）

標準ライブラリのみ。Python 3.9 互換。
"""

import argparse
import collections
import difflib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

RESULTS_JSON = os.path.join(ROOT, "outputs", "rust", "ours-bmc-v4bypass", "results.json")
ZIZMOR_DIR = os.path.join(ROOT, "benchmarks", "results", "zizmor")
CODEQL_DIR = os.path.join(ROOT, "benchmarks", "results", "codeql")
SUMMARY_MD = os.path.join(ROOT, "benchmarks", "results", "summary.md")

# 現行 summary.md の行順（v4 見出し直後の表 3 行）に合わせる。
CONFIG_IDS = ["BASE-unity-mac", "NEG-matrix-keymismatch", "POS-matrix-reroute"]

# ---- 歴史的経緯・定型文はリテラル保持（実データから再現しない） ----

HEADING = "## 変異コーパス v4（2026-11-27、cache-mode: write bypass で 2026-11-28 深夜に再実測）"

INTRO = (
    "コーパス: `benchmarks/corpus-mut-v4/`（BASE-unity-mac / POS-matrix-reroute / "
    "NEG-matrix-keymismatch）。reroute は `workflow_run` 起動のため既定では cache 書き込みが "
    "read-only ゲートに不発し（A2 裁定 2026-11-28）、POS/NEG の `02-reroute.yml` は公式 bypass "
    "`cache-mode: write` を workflow レベルに宣言した再生成版。ラベル期待は "
    "`mutation_labels_v4.tsv`。本検証器列は BMC 判定のみ（CTL レーンは未実施）。内訳は "
    "`outputs/rust/ours-bmc-v4bypass/results.json` の実測値そのもので、方法は "
    "`mutation-bmc-v4.md` §5 と同法（`benchmarks/bmc_lane/run_v4bypass.sh`）。"
)

TABLE_HEADER = "| 構成 | 本検証器 (BMC k≤40) | Zizmor | CodeQL |"
TABLE_SEP = "|---|---|---|---|"

NOTE = (
    "> 注: 本検証器列は BMC（NuSMV 2.7.0 ローカル、zigzag k-induction、k ≤ 40、プロパティ 7 本/構成。"
    "`outputs/rust/ours-bmc-v4bypass/results.json`、`benchmarks/bmc_lane/run_v4bypass.sh`、"
    "HEAD 現行の `cargo build --locked` 同起動内バイナリ）。bypass 前の旧 corpus で走らせた "
    "`outputs/rust/ours-bmc-2119832/` は記録として保持（旧 corpus の probe はハッシュ固定済みで、"
    "BASE-unity-mac はコーパス・モデルともに同一: probe.smv バイト一致、判定 7 本すべて不変）。"
    "Zizmor は 1.33.1 を bypass corpus で再実行（`.tools/bin/zizmor --format json <コーパス dir>`、"
    "既定のオフラインモード。集計は上表の既存 17 構成と同じ ident + severity 別件数。"
    "`cache-mode: write` 宣言により POS/NEG で cache-poisoning [High] が新たに検出）。"
    "CodeQL はコンテナ実行制約で bypass corpus 未再走、`run_baselines.sh` 世代の値（bypass 前 corpus の記録。"
    "linux/arm64 コンテナ `tbv-codeql:local`、CodeQL CLI 2.27.6、`codeql database create "
    "--language=actions` → `codeql database analyze --download codeql/actions-queries`、"
    "クエリパック 0.6.41）。`selfcheck_mut.py` は v4 ラベルを統合済み（v3+v4 統合で一致 15 / "
    "不一致 0 / 未決 4、`mutation-selfcheck.md`。v4 実測は本節の新レーンへ更新済みだが "
    "selfcheck の読み先は旧レーンログのまま。更新は lead 判断）。"
)

NO_FINDINGS = "検出なし"
DOT = "・"          # 全角中黒（現行文面の区切り）
X = "\u00d7"        # 現行文面の件数記号 ×


def _load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def bmc_cell(config_id, results):
    """本検証器列: 到達 n（prop k=…）・証明 m・未決 l（未決: 性質名 / …）。

    verdict は reachable / proven-unreachable / undecided。列挙順は
    results.json の props の JSON 挿入順（現行文面と一致。アルファベット順ではない）。
    到達の括弧内は "性質名 k=<反例長>" を DOT 区切り。到達 0 のときだけ未決の
    括弧内に "未決: " プレフィックスが付く（現行 3 行からの逆算。到達がある行は無し）。
    """
    props = results["configs"][config_id]["props"]
    reached = []      # [(prop, k)]
    proven = 0
    undecided = []    # [prop]
    for name, p in props.items():
        verdict = p["verdict"]
        if verdict == "reachable":
            reached.append((name, p["k"]))
        elif verdict == "proven-unreachable":
            proven += 1
        elif verdict == "undecided":
            undecided.append(name)
        else:
            raise ValueError("%s: 不明な verdict: %r" % (config_id, verdict))
    parts = []
    reach_txt = "到達 %d" % len(reached)
    if reached:
        inner = DOT.join("%s k=%s" % (name, k) for name, k in reached)
        reach_txt += "（%s）" % inner
    parts.append(reach_txt)
    parts.append("証明 %d" % proven)
    und_txt = "未決 %d" % len(undecided)
    if undecided:
        prefix = "未決: " if not reached else ""
        und_txt += "（%s%s）" % (prefix, " / ".join(undecided))
    parts.append(und_txt)
    return DOT.join(parts)


def zizmor_cell(config_id):
    """Zizmor 列: "rule [Severity]×count; …"。

    既存 17 構成表セルから逆算した集計:
      - severity は item["determinations"]["severity"]（トップレベル severity ではない）
      - (ident, severity) で件数集計し、ident → severity の辞書順ソート
        （例: template-injection [High] < [Informational] < [Low]。出現順・件数順ではない）
      - 旧世代書式 {"findings": [...]} の dict にも対応（空 findings → 検出なし）
    """
    data = _load_json(os.path.join(ZIZMOR_DIR, config_id + ".json"))
    findings = data["findings"] if isinstance(data, dict) else data
    counts = collections.Counter()
    for item in findings:
        counts[(item["ident"], item["determinations"]["severity"])] += 1
    if not counts:
        return NO_FINDINGS
    return "; ".join(
        "%s [%s]%s%d" % (rule, sev, X, n)
        for (rule, sev), n in sorted(counts.items())
    )


def codeql_cell(config_id):
    """CodeQL 列: "ruleId×count; …"。既存 v3 セルと同様に results[].ruleId を
    件数集計し ruleId の辞書順（ruleId は SARIF 表記のまま。0 件は検出なし）。"""
    data = _load_json(os.path.join(CODEQL_DIR, config_id + ".sarif"))
    counts = collections.Counter()
    for run in data.get("runs", []):
        for res in run.get("results", []):
            counts[res["ruleId"]] += 1
    if not counts:
        return NO_FINDINGS
    return "; ".join(
        "%s%s%d" % (rule, X, n) for rule, n in sorted(counts.items())
    )


def generate_section():
    results = _load_json(RESULTS_JSON)
    lines = [HEADING, "", INTRO, "", TABLE_HEADER, TABLE_SEP]
    for config_id in CONFIG_IDS:
        cells = (
            bmc_cell(config_id, results),
            zizmor_cell(config_id),
            codeql_cell(config_id),
        )
        lines.append("| %s | %s | %s | %s |" % (config_id, cells[0], cells[1], cells[2]))
    lines.extend(["", NOTE])
    return "\n".join(lines) + "\n"


def extract_section(md_text):
    """summary.md から v4 節（見出し行〜ファイル末尾）を取り出す。"""
    idx = md_text.index(HEADING)
    return md_text[idx:]


def check():
    with open(SUMMARY_MD, encoding="utf-8") as f:
        current = extract_section(f.read())
    generated = generate_section()
    if generated == current:
        print("OK: 生成 Markdown は benchmarks/results/summary.md の v4 節と完全一致")
        return 0
    diff = difflib.unified_diff(
        current.splitlines(keepends=True),
        generated.splitlines(keepends=True),
        fromfile="summary.md (current v4 section)",
        tofile="gen_v4_section.py (generated)",
    )
    sys.stdout.writelines(diff)
    return 1


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="summary.md の変異コーパス v4 節を実データから再現生成する"
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="summary.md の該当節と比較し、一致なら exit 0、不一致なら差分表示で exit 1",
    )
    args = parser.parse_args(argv)
    if args.check:
        return check()
    sys.stdout.write(generate_section())
    return 0


if __name__ == "__main__":
    sys.exit(main())
