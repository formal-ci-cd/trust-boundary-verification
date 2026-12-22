"""Interpret completed traces; existence of one path is not universality."""

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v171"))
from endings import files, index
from measure import dump, evaluate, need, read, stages, witness
from trace165 import decode

PIN = "2eb3889d2d766d4d2809674d589a298a303b3ddc5883835f930a8bc6a841eff4"


def bind(m, r):
    need(
        [x["run"] for x in m["ir"]["jobs"]] == [0, 1]
        and len(m["object_receipts"]) == 1,
        "template",
    )
    need(m.get("require_artifact_selection", False) == r["params"][-1], "choice mode")
    done = "(pc_j1 = done | pc_j1 = failed)"
    spec = stages()
    spec.update(
        done=done,
        yes=f"({done} & pr_object_restored)",
        no=f"({done} & !pr_object_restored)",
        saved_but_not_restored=f"({done} & pr_object_available & !pr_object_restored)",
        without_save=f"({done} & !pr_object_available)",
    )
    return spec


def inspect(m, ans, blocks):
    need(ans["done"] == (ans["yes"] or ans["no"]), "partition")
    need(
        ans["no"] == (ans["saved_but_not_restored"] or ans["without_save"]),
        "explanation",
    )
    need(ans["yes"] == ans["p2"], "receipt")
    evidence = {}
    for tag in ["yes", "no", "without_save", "saved_but_not_restored"]:
        if not ans[tag]:
            continue
        states, _ = decode(blocks[tag])
        final = states[-1]
        need(
            final["pc_j1"] in ["done", "failed"]
            and final["pc_j0"] in ["done", "failed"],
            "final",
        )
        if tag == "yes":
            evidence[tag] = witness(blocks[tag], m, "p2")
        else:
            [flag] = m["run_pair"]["object_restorations"].values()
            [candidate] = m["objects"]
            need(all(s[flag] == "FALSE" for s in states), "prior receipt")
            present = final[candidate["id"]] == "TRUE"
            if tag != "no":
                need(present == (tag == "saved_but_not_restored"), "store")
            evidence[tag] = [len(states), present, final["pc_j1"]]
    return evidence


def classify(d, labels, results):
    finding = {
        "pin": PIN,
        "groups": {},
        "missing": {},
        "mismatch": [],
        "paired_changes": [],
    }
    for k, item in labels.items():
        row = results[k]
        if "unknown" in row:
            finding["missing"][k] = row["unknown"]
            continue
        a = row["answers"]
        mode, selected = item["params"][-2:]
        group = ("assume" if mode else "free") + (
            "_require" if selected else "_optional"
        )
        c = finding["groups"].setdefault(group, Counter())
        c["n"] += 1
        label = {
            (True, True): "both",
            (True, False): "only_receipt",
            (False, True): "only_absence",
            (False, False): "no_terminal",
        }[(a["yes"], a["no"])]
        c[label] += 1
        c["concrete_mixed"] += item["mixed_concrete"]
        c["mixed_agreement"] += item["mixed_concrete"] == (label == "both")
        expected = item["expected"]
        if any(a[name] != v for name, v in expected.items()):
            finding["mismatch"].append(k)
        if selected and "answers" in results[k[:-1] + "0"]:
            prior = results[k[:-1] + "0"]["answers"]
            if prior["p2"] != a["p2"]:
                finding["paired_changes"].append(k)
            c["absence_removed"] += prior["no"] and not a["no"]
    return finding


if __name__ == "__main__":
    src, d, b = map(Path, sys.argv[1:4])
    audit = "--audit" in sys.argv
    p = d / "plan.json"
    need(index(src) == read(p.read_bytes()), "frozen")
    labels, rows = evaluate(
        p, d / "trials", b.resolve(), audit, PIN, files, bind, inspect
    )
    report = classify(d, labels, rows)
    dest = d / "results.json"
    if not audit:
        dump(dest, report)
    need(read(dest.read_bytes()) == report, "recount")
    print(
        report["groups"], len(report["mismatch"]), Counter(report["missing"].values())
    )
