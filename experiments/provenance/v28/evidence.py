"""Connect disjoint observation questions without merging populations or trials."""

import argparse
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(p):
    return json.loads(p.read_bytes())


def check(ok, why):
    if not ok:
        raise ValueError(why)


def count(root):
    v = read(root / "overall/availability.json")
    trace = read(root / "final-transitions/events.json")
    member = read(root / "overall/members.json")
    plan = read(root / "named/plan.json")
    inputs = read(root / "cohort/records.json")
    meta = {"free/" + r["key"]: r for r in inputs if r.get("media")}
    check(len(v) == 2 * len(meta) and set(v) == set(trace), "cohort")
    check(set(member) == set(plan), "member")
    stats = Counter()
    grouped = Counter()
    overlap = Counter()
    for key, r in meta.items():
        off = v[key.replace("free/", "off/")]
        row = v[key]
        for q in ["choice", "decline", "receipt"]:
            check(row[q]["answer"] in ("reach", "unreachable"), "no answer")
        for q in ["decline", "receipt"]:
            check(row[q]["answer"] == off[q]["answer"], "control")
        check(row["choice"]["answer"] == row["decline"]["answer"], "choice")
        has_receipt = row["receipt"]["answer"] == "reach"
        both = row["choice"]["answer"] == "reach"
        check(has_receipt == bool(trace[key]), "step ordering")
        events = {e["choice"] for e in trace[key]}
        check(both == ({"read", "decline"} <= events), "history")
        check(not both or has_receipt, "no transfer")
        category = "both" if both else ("receipt_only" if has_receipt else "no_receipt")
        stats[category] += 1
        candidates = [
            m for m, t in plan.items() if t["folder"].split("/")[-1] == r["key"]
        ]
        types = {plan[m]["folder"].split("-")[0] for m in candidates}
        check(len(types) <= 1, "ambiguous population")
        tag = next(iter(types), "none")
        check((tag == "original") == bool(r["named"]), "name drift")
        for m in candidates:
            labels = {member[m][q]["answer"] for q in ["choice", "decline", "receipt"]}
            check(labels in [{"reach"}, {"unreachable"}], "named observation")
        answer = (
            "both"
            if any(member[m]["choice"]["answer"] == "reach" for m in candidates)
            else "unreachable"
            if candidates
            else "no_candidate"
        )
        grouped[category, r["media"], tag, answer] += 1
        overlap[category, tag, answer] += 1
    check(len(meta) == 92 and len(member) == 177 and len(inputs) == 1000, "population")
    return {
        "single_yaml": len(inputs),
        "compiled": sum(not r["exit"] for r in inputs),
        "with_object": sum(bool(r.get("objects")) for r in inputs),
        "with_receipt_candidate": len(meta),
        "reach": dict(stats),
        "detailed": [list(k) + [n] for k, n in sorted(grouped.items())],
        "joined": [list(k) + [n] for k, n in sorted(overlap.items())],
    }


def compare():
    result = read(ROOT / "v20/summary.json")["unique"]
    table = {}
    for group, x in result.items():
        p = x["policy"]
        n = x["pairs"]
        check(
            sum(p.values()) == n
            and p["changed"] == x["changed_argument"] + x["changed_call"],
            "labels",
        )
        table[group] = {
            "pairs": n,
            "L2": p["changed"] + p["linked_same"],
            "read_no_difference": p["linked_same"],
            "simulated_difference": p["changed"],
            "no_write": p["no_write"],
            "not_linked": p["not_linked"],
        }
        for tool in ("default", "broad", "zizmor"):
            check(
                sum(x[tool]["by_policy"].values()) == x[tool]["warning_pairs"],
                "warning totals",
            )
            table[group][tool] = x[tool]["warning_pairs"]
    for k, n in table["all"].items():
        check(n == table["artifact"][k] + table["cache"][k], "sum")
    return table


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("prior", type=Path)
    p.add_argument("output", type=Path)
    opt = p.parse_args()
    result = {"archived": count(opt.prior), "synthetic": compare()}
    with opt.output.open("x") as fp:
        print(json.dumps(result, indent=2, sort_keys=True), file=fp)
    print(result["archived"]["joined"])
