#!/usr/bin/env python3
"""ZizmorとCodeQLの結果を構成別に1表へ集計する.

使い方: python3 benchmarks/summarize.py
出力: benchmarks/results/summary.md （構成 × ルール id の検出表）
"""
import json
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RES = ROOT / "results"
OUT = RES / "summary.md"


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


def main():
    cases = sorted(set(p.stem for p in (RES / "zizmor").glob("*.json")) |
                   set(p.stem for p in (RES / "ours").glob("*.json")))
    md = ["# Zizmor・CodeQL・本検証器 の検出比較",
          "",
          "> 注: 本検証器列の一部は 11/24 イメージ・バイナリ（legacy）での計測を含む。HEAD 再実行（2026-11-27 03:30 以降）が届き次第差し替え。来歴は `morning-report.md` 第2訂正参照。",
          "",
          "| 構成 | 本検証器 | Zizmor | CodeQL |", "|---|---|---|---|"]
    for case in cases:
        z = zizmor_rules(case)
        c = codeql_rules(case)
        o = ours_summary(case)
        fmt = lambda d: "—" if d is None else (
            d if isinstance(d, str) else ("検出なし" if not d else "; ".join(
                f"{k}×{v}" for k, v in sorted(d.items()))))
        md.append(f"| {case} | {fmt(o)} | {fmt(z)} | {fmt(c)} |")
    OUT.write_text("\n".join(md) + "\n")
    print(OUT)


if __name__ == "__main__":
    main()
