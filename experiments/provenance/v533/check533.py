"""Reconcile normalized observations and old public-correction counts without invoking tools."""

import csv
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v443"))
import fixed533
from compare443 import TOOLS, differences
from offline533 import (
    HERE,
    IMAGE,
    PACK,
    VERSION,
    ZIZMOR,
    V,
    fixture,
    inputs,
    need,
    read,
    save,
    sha,
)

HISTORICAL = V.parent / "public-cases/registry/evaluation/comparison-induction.csv"


def historical():
    raw = HISTORICAL.read_bytes()
    digest = sha(raw)
    need(
        digest == "e30a131b6a7b639e5470636ab1729c58de9c94f02964272764d630e14d76f8e9",
        "historical input",
    )
    header, *rows = csv.reader(raw.decode("utf-8-sig").splitlines())
    need(
        len(rows) == 12 and "CodeQL" in header[2] and "zizmor" in header[3],
        "historical columns",
    )
    groups = {}
    for label, _, codeql, zizmor, _ in rows:
        key, side = label.split(" ")
        values = []
        for text in (codeql, zizmor):
            [number] = re.findall(r"（(\d+)）$", text)
            values.append(int(number))
        pair = groups.setdefault(key, {})
        need(side[0] in "前後" and side[0] not in pair, label)
        pair[side[0]] = values
    need(
        len(groups) == 6 and all(set(r) == {"前", "後"} for r in groups.values()),
        "historical pairs",
    )
    return {
        "input": digest,
        "tools": ["CodeQL default", "zizmor regular"],
        "pre_post": groups,
    }


def validated(doc, roster, filename):
    need(
        doc["inputs"] == roster == read((HERE / filename).read_bytes()),
        "input binding",
    )
    need(
        doc["rules"] == read((V / "v356/scanners.json").read_bytes())["rules"]
        and doc["codeql"] == VERSION
        and doc["pack"] == PACK
        and doc["image"] == IMAGE
        and doc["zizmor"] == ZIZMOR,
        "tool binding",
    )
    obs = doc["records"]
    need(obs.keys() == roster.keys(), "incomplete")
    rows = {}
    for key, r in obs.items():
        files = (
            {n: (fixed533.BASE / n).read_bytes() for n in roster[key]["hashes"]}
            if filename == "fixed-inputs.json"
            else fixture("free", key)[0]
        )
        need(
            set(r["alerts"]) == set(r["sarif"]) == set(TOOLS)
            and all(len(bytes.fromhex(h)) == 32 for h in r["sarif"].values()),
            key,
        )
        labels = {}
        for tool, findings in r["alerts"].items():
            for rule, positions in findings:
                need(
                    positions
                    and (
                        rule.startswith("zizmor/")
                        if tool == "zizmor"
                        else rule in doc["rules"][tool]
                    ),
                    key,
                )
                for name, start, end in positions:
                    need(
                        name in roster[key]["hashes"]
                        and 1 <= start <= end <= len(files[name].splitlines()),
                        key,
                    )
            labels[tool] = dict(Counter(rule for rule, _ in findings))
        rows[key] = labels
    return rows


def fixed_counts():
    raw = (HERE / "fixed-records.json").read_bytes()
    need(
        sha(raw) == "7f6bd111a60e2e865440fdc152a39e9fbc05a72db9f752a9ecf171d8be33b5c0",
        "fixed normalized archive",
    )
    doc = read(raw)
    labels = validated(doc, fixed533.inputs(), "fixed-inputs.json")
    for k, row in doc["records"].items():
        expected = [["zizmor/dangerous-triggers", [[f"{k}-reader.yml", 3, 3]]]]
        if k == "call":
            expected.append(["zizmor/self-repository", [["call-source.yml", 7, 7]]])
        need(row["alerts"] == {"default": [], "broad": [], "zizmor": expected}, k)
    return labels


def compare(doc):
    obs = doc["records"]
    findings = validated(doc, inputs(), "inputs.json")
    rows = {}
    for key, labels in findings.items():
        _, base = fixture("free", key)
        model = {}
        for policy, rec in [("free", base), ("always", fixture("always", key)[1])]:
            need(
                "unknown" not in rec
                and not rec["timeout"]
                and not rec["exit"]
                and len(rec["positive"]) == 7
                and all(type(x) is bool for x in rec["positive"].values()),
                key,
            )
            # v524 stores reachability after negating the AG !... answer.
            model[policy] = {
                k.removeprefix("no_"): v for k, v in rec["positive"].items()
            }
        rows[key] = {"alerts_by_rule": labels, "reachable": model}
    return {
        "cases": rows,
        "changes_vs_base": {
            m: {
                t: differences(obs["base"]["alerts"][t], obs[m]["alerts"][t])
                for t in TOOLS
            }
            for m in ("read", "skip")
        },
        "historical": historical(),
    }


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--record"]), "flag")
    raw = (HERE / "records.json").read_bytes()
    need(
        sha(raw) == "8bbd47cd4385284d3b2bbe5e62768ce3239c4e09214f6aa5d8f92b8683e661d1",
        "normalized archive",
    )
    print("fixed:", len(fixed_counts()), "pairs")
    summary = compare(read(raw))
    p = HERE / "summary.json"
    if sys.argv[1:]:
        save(p, summary)
    need(summary == read(p.read_bytes()), "summary")
    print(
        "synthetic",
        len(summary["cases"]),
        "tools",
        len(TOOLS),
        "historical",
        len(summary["historical"]["pre_post"]),
    )
    print(summary["changes_vs_base"])
