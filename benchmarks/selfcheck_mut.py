#!/usr/bin/env python3
"""変異コーパスの期待ラベル × 本検証器判定（CTL/BMC）の一貫表を作る.

使い方: python3 benchmarks/selfcheck_mut.py
入力: results/mutation_labels.tsv, results/ours/<id>.json (CTL), outputs/rust/mut-bmc/*.probe.log (BMC)
出力: results/mutation-selfcheck.md
"""
import csv
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from parse_bmc import PROPS, TRUE_RE, FALSE_RE  # noqa: E402

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
BMC_DIR = ROOT.parent / "outputs" / "rust" / "mut-bmc"

# ラベル記述（"transfer=reachable;untrusted_saved=reachable..."）の解析
LABEL_RE = re.compile(r"(\w+)=(reachable|unreachable)")


def ctl_props(cid):
    p = RESULTS / "ours" / f"{cid}.json"
    if not p.is_file():
        return None
    d = json.loads(p.read_text())
    if not d.get("properties"):
        return None
    # AG !prop → value True は「不達」
    return {pp["expression"].replace("AG !", ""):
            ("unreachable" if pp["value"] else "reachable")
            for pp in d["properties"] if pp["expression"].startswith("AG !")}


def bmc_props(cid):
    # HEAD ビルドの結果を優先、legacy（11/24 バイナリ）へフォールバック
    for bmc in (BMC_DIR.parent / "mut-bmc-head", BMC_DIR):
        log = bmc / f"{cid}.probe.log"
        if log.is_file():
            txt = log.read_text(errors="replace")
            v = {}
            for m in TRUE_RE.finditer(txt):
                v[m.group(1)] = "unreachable"  # BMC 不変量証明 = CTLSPEC 不達と同一方向
            for m in FALSE_RE.finditer(txt):
                v[m.group(1)] = "reachable"
            return v
    return None


def main():
    rows = list(csv.DictReader(open(RESULTS / "mutation_labels.tsv"), delimiter="\t"))
    md = ["# 変異コーパス自己検証表（期待 × CTL × BMC）", "",
          "| 構成 | 性質 | 期待 | CTL | BMC | 一致 |", "|---|---|---|---|---|---|"]
    n_ok = n_bad = n_open = 0
    for r in rows:
        cid = r["case"]
        exp = dict(LABEL_RE.findall(r["expected"]))
        c = ctl_props(cid)
        b = bmc_props(cid)
        for prop in PROPS:
            if prop not in exp:
                continue
            cv = (c or {}).get(prop, "—")
            bv = (b or {}).get(prop, "—")
            marks = {cv, bv} - {"—"}
            if marks and all(m == exp[prop] for m in marks):
                ok = "○"; n_ok += 1
            elif marks and any(m != exp[prop] for m in marks):
                ok = "✗"; n_bad += 1
            else:
                ok = "?"; n_open += 1
            md.append(f"| {cid} | {prop} | {exp[prop]} | {cv} | {bv} | {ok} |")
    md.append("")
    md.append(f"一致 {n_ok} / 不一致 {n_bad} / 未決 {n_open}")
    out = RESULTS / "mutation-selfcheck.md"
    out.write_text("\n".join(md) + "\n")
    print(out)


if __name__ == "__main__":
    main()
