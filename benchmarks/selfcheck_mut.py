#!/usr/bin/env python3
"""変異コーパスの期待ラベル × 本検証器判定（CTL/BMC）の一貫表を作る.

使い方: python3 benchmarks/selfcheck_mut.py [--labels F [--labels F ...]] [--check]
入力: results/mutation_labels.tsv (v3) と results/mutation_labels_v4.tsv (v4)、
      results/ours/<id>.json (CTL), outputs/rust/mut-bmc*/・ours-bmc-2119832/*.probe.log (BMC)
      ※ --labels を省略した既定は v3→v4 の順。v3 単独で回す場合は
         --labels results/mutation_labels.tsv で従来の固定読み込みと同じ表になる。
出力: docs/generated/mutation-selfcheck.md
      (--check 指定時、不一致 1 件以上で exit 1。v3 単独 PASS 確認用の最小自己検証)
"""
import argparse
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
# v4 の BMC ログ (HEAD 2119832 世代, outputs/rust/ours-bmc-2119832/)
BMC_DIR_V4 = ROOT.parent / "outputs" / "rust" / "ours-bmc-v4bypass"  # bypass 後コーパス（2026-11-28 夜、旧 2119832 は bypass 前記録）
DEFAULT_LABELS = ["mutation_labels.tsv", "mutation_labels_v4.tsv"]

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
    # HEAD ビルドの結果を優先、legacy（11/24 バイナリ）へフォールバック。
    # v4 構成のログは ours-bmc-2119832 のみに存在するので末尾で拾う。
    for bmc in (BMC_DIR.parent / "mut-bmc-head", BMC_DIR, BMC_DIR_V4):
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
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--labels", action="append", metavar="TSV",
                    help="ラベル TSV。省略時は " + " → ".join(DEFAULT_LABELS) + " の順")
    ap.add_argument("--check", action="store_true",
                    help="不一致が 1 件以上あれば exit 1 (自己検証)")
    args = ap.parse_args()

    md = ["# 旧変異コーパスの期待値照合", "",
          "保存済み旧モデルの結果です．現行200件の評価は[評価](../evaluation.md)を参照してください．", "",
          "| 構成 | 性質 | 期待 | CTL | BMC | 一致 |", "|---|---|---|---|---|---|"]
    n_ok = n_bad = n_open = 0
    for label_file in args.labels or DEFAULT_LABELS:
        p = Path(label_file)
        if not p.is_absolute():
            p = RESULTS / p.name if not p.exists() else p
        rows = list(csv.DictReader(open(p), delimiter="\t"))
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
    out = ROOT.parent / "docs" / "generated" / "mutation-selfcheck.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(md) + "\n")
    print(out)
    if args.check and n_bad:
        sys.exit(1)


if __name__ == "__main__":
    main()
