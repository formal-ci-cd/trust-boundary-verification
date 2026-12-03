#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Zizmor・CodeQL・本検証器 の検出比較表（summary.md）を機械的に再生成する.

使い方:
  python3 benchmarks/summarize.py          # docs/generated/summary.md を再生成（上書き）
  python3 benchmarks/summarize.py --check  # 再生成版と committed 版を比較。差分ゼロで exit 0

出力 summary.md の合成順序（手編集が再生成で消えない構造にする）:
  1. 見出し
  2. 注記ブロック … docs/generated/summary_notes.md の内容そのまま（限界実測の
     手編集注記は notes 側に置く。以后 summary.md 本体への手編集はしない）
  3. 本表（構成 × ルール id の検出表）。行は benchmarks/results/ours/*.json の
     構成 id。変異コーパス v4 の 3 構成（BASE-unity-mac 等）は本表ではなく
     v4 節側に置くため、ここから除外する
  4. 変異コーパス v4 節 … gen_v4_section.generate_section() の出力をそのまま
     （gen_v4_section.py --check と同じ生成経路。実データ由来の再生成）

注記ブロックのフォールバック（notes ファイルが無いときだけ）:
  benchmarks/results/provenance_legacy.tsv に provenance unknown（git rev または
  model sha 列が unknown）の行がある場合のみ、「古いバイナリ（legacy）を含む可能」
  の注記を条件付きで出す。unknown が無ければ注記ブロック自体を出さない。
  無条件で「古いバイナリを含む」注記に戻ることはない。
  （notes ファイルがある場合も、tsv に unknown があれば stderr に警告を出す。
  注記文言と実測来歴の食い違いを --check の差分ゼロのまま放置しないため。）

標準ライブラリのみ。Python 3.9 互換。
"""
import json
import sys
from pathlib import Path

# gen_v4_section の import で __pycache__ を増やさない（benchmarks/ 直下に展開される）
sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parent
RES = ROOT / "results"
OUT = ROOT.parent / "docs" / "generated" / "summary.md"
NOTES = OUT.with_name("summary_notes.md")
LEGACY_TSV = RES / "provenance_legacy.tsv"

TITLE = "# 旧評価の自動比較表（2026-11-27〜28）"
TABLE_HEADER = "| 構成 | 本検証器 | Zizmor | CodeQL |"
TABLE_SEP = "|---|---|---|---|"

# v4 節の 3 構成。本表（corpus / corpus-mut の 19 構成）ではなく v4 節が担う。
V4_IDS = {"BASE-unity-mac", "NEG-matrix-keymismatch", "POS-matrix-reroute"}


def zizmor_rules(case):
    path = RES / "zizmor" / f"{case}.json"
    if not path.is_file() or path.stat().st_size == 0:
        return None
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError:
        return "parse-error"
    findings = data if isinstance(data, list) else data.get("findings", [])
    agg = {}
    for f in findings:
        rule = f.get("ident", "unknown")
        sev = (f.get("determinations") or {}).get("severity", "?")
        key = f"{rule} [{sev}]"
        agg[key] = agg.get(key, 0) + 1
    return agg


def codeql_rules(case):
    path = RES / "codeql" / f"{case}.sarif"
    if not path.is_file() or path.stat().st_size == 0:
        return None
    data = json.loads(path.read_text())
    rules = {}
    for run in data.get("runs", []):
        titles = {r.get("id"): r.get("shortDescription", {}).get("text", "")
                  for tool in [run.get("tool", {}).get("driver", {})]
                  for r in tool.get("rules", [])}
        for result in run.get("results", []):
            rid = result.get("ruleId", "?")
            rules[rid] = rules.get(rid, 0) + 1
    return rules


def ours_summary(case):
    path = RES / "ours" / f"{case}.json"
    if not path.is_file() or path.stat().st_size == 0:
        return None
    try:
        d = json.loads(path.read_text())
    except json.JSONDecodeError:
        return "parse-error"
    status = d.get("status", "?")
    false_props = [p["expression"] for p in d.get("properties", []) if p.get("value") is False]
    if status.startswith("completed"):
        return f"{status.replace('completed-', '')} / 反例 {len(false_props)}"
    # CTL 不決なら BMC probe.log をフォールバック表示
    for bmc_dir in (ROOT.parent / "outputs" / "rust" / "mut-bmc-head",
                    ROOT.parent / "outputs" / "rust" / "unity-bmc",
                    ROOT.parent / "outputs" / "rust" / "mut-bmc",
                    ROOT.parent / "outputs" / "rust" / "oss-bmc"):
        log = bmc_dir / f"{case}.probe.log"
        if log.is_file():
            txt = log.read_text(errors="replace")
            import re as _re
            tr = len(_re.findall(r"invariant\s+!\w+\s+is false", txt))
            un = len(_re.findall(r"invariant\s+!\w+\s+is true", txt))
            return f"CTL不決/BMC: 到達{tr}・不達証明{un}"
    return status


def provenance_unknown_count():
    """provenance_legacy.tsv で git rev 列または model sha 列が unknown の行数.

    tsv が存在しない（まだ抽出していない）ときは unknown 数 0 とは断定しないため
    ファイル不在を None で返し、呼び出し側で「来歴不明」として扱う。
    """
    if not LEGACY_TSV.is_file():
        return None
    n = 0
    for line in LEGACY_TSV.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) >= 3 and (cols[1] == "unknown" or cols[2] == "unknown"):
            n += 1
    return n


def note_block():
    """注記ブロックのテキスト（先行する空行・後行の空行は render 側で入れる）."""
    unknowns = provenance_unknown_count()
    if NOTES.is_file():
        if unknowns:
            sys.stderr.write(
                "warning: %s の provenance_legacy.tsv に来歴 unknown の id が %d 件。"
                "summary_notes.md の注記文言（legacy を含まない等の断定）と照合せよ。\n"
                % (RES, unknowns))
        if unknowns is None:
            sys.stderr.write(
                "warning: benchmarks/results/provenance_legacy.tsv が無い。"
                "collect_provenance.py で既存 ours/*.json の来歴を抽出せよ。\n")
        return NOTES.read_text(encoding="utf-8").rstrip("\n")
    # notes 不在のフォールバック: provenance unknown があるときだけ legacy 注記
    if unknowns is None or unknowns > 0:
        if unknowns is None:
            detail = "ours/*.json の来歴抽出（provenance_legacy.tsv）が未実施"
        else:
            detail = ("%d id の検証器バイナリ・モデル来歴が unknown"
                      "（`provenance_legacy.tsv` 参照）" % unknowns)
        return ("> 注: 本表は results/ JSON から再生成した。%s。"
                "古いバイナリ（legacy）での計測を含む可能性がある。" % detail)
    return None


def render():
    import gen_v4_section  # 同じ benchmarks/ ディレクトリ。--check と同一経路
    cases = sorted(p.stem for p in (RES / "ours").glob("*.json"))
    cases = [c for c in cases if c not in V4_IDS]
    lines = [TITLE, ""]
    nb = note_block()
    if nb:
        lines.append(nb)
        lines.append("")
    lines.append(TABLE_HEADER)
    lines.append(TABLE_SEP)
    for case in cases:
        z = zizmor_rules(case)
        c = codeql_rules(case)
        o = ours_summary(case)
        fmt = lambda d: "—" if d is None else (
            d if isinstance(d, str) else ("検出なし" if not d else "; ".join(
                f"{k}×{v}" for k, v in sorted(d.items()))))
        lines.append(f"| {case} | {fmt(o)} | {fmt(z)} | {fmt(c)} |")
    md = "\n".join(lines) + "\n"
    md += "\n" + gen_v4_section.generate_section()
    return md


def main(argv):
    check = "--check" in argv
    md = render()
    if check:
        committed = OUT.read_text(encoding="utf-8") if OUT.is_file() else ""
        if md == committed:
            print("OK: 再生成版は docs/generated/summary.md と完全一致（差分ゼロ）")
            return 0
        import difflib
        sys.stdout.writelines(difflib.unified_diff(
            committed.splitlines(keepends=True),
            md.splitlines(keepends=True),
            fromfile="docs/generated/summary.md (saved)",
            tofile="summarize.py render (regenerated)",
        ))
        return 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(md, encoding="utf-8")
    print(OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
