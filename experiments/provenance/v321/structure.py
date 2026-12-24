"""Fixed sample structural replay. No property checking or per-project output."""

import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v299"), str(V / "v303")]
from residuals import missing_positions
from sites299 import calculate, check, group, indices, keys, layer, read, target, write


def measure(store, previous, current):
    a, b = [calculate(store, d) for d in (previous, current)]
    for key in ("solver", "root_identities", "occurrences", "distinct_positions"):
        check(a[key] == b[key], key)
    saved = read(V / "v299/summary.json")
    if a["binary"] == saved["now"]:
        check(a["strata"]["total"] == saved["all"], "published totals")
        check(
            missing_positions(store, previous)
            == read(V / "v303/summary.json")["missing"],
            "prior gaps",
        )
    with (store / "index.csv").open() as f:
        rows = {r["key"]: r for r in csv.DictReader(f)}
    trials = [read(d / "results.json") for d in (previous, current)]
    tables = defaultdict(Counter)
    delta = Counter()
    for k, g in read(store / "resolved.json").items():
        ops = [e for e in g["edges"] if target(e)]
        both = [
            indices(g, d, r, k, ops)
            for d, r in zip((previous, current), trials, strict=True)
        ]
        left, right = both
        for r in trials:
            check(r[k].keys() == trials[0][k].keys(), "arms")
        for arm in trials[0][k]:
            u, v = [r[k][arm] for r in trials]
            tables["arm-" + arm][u["status"] + "-" + v["status"]] += 1
            if u["status"] == v["status"] == "flat" and u["model"] != v["model"]:
                delta["model-changed-" + arm] += 1
        delta["changed_arm"] += left[0] != right[0]
        for e, old, new in zip(ops, left[1], right[1], strict=True):
            family = (
                "cache" if e["ref"].lower().startswith("actions/cache") else "artifact"
            )
            tables["sites-" + family][old + "-" + new] += 1
            if old != new:
                tables["location-" + family][layer(g, e) + "/" + old + "-" + new] += 1
        art = [
            i
            for i, e in enumerate(ops)
            if not e["ref"].lower().startswith("actions/cache")
        ]
        if not art:
            continue
        role = sorted(
            {
                "receive" if "download-artifact" in ops[i]["ref"].lower() else "save"
                for i in art
            }
        )
        grades = []
        for label, (_, marks, syms, codes) in zip(
            ("before", "after"), both, strict=True
        ):
            grade = group([marks[i] for i in art])
            grades.append(grade)
            tables[label + "-roles"]["+".join(role) + "/" + grade] += 1
            gaps = any(int(rows[k][f]) for f in ("action_gaps", "workflow_gaps"))
            symbolic = any(address in syms for i in art for address in keys(g, ops[i]))
            c = tables[label + "-artifact"]
            c["total"] += 1
            c[grade] += 1
            if grade != "complete" or gaps:
                continue
            c["all_refs"] += 1
            if symbolic:
                continue
            c["no_symbolic_sites"] += 1
            if "expression" in codes:
                continue
            c["no_expression_diag"] += 1
        tables["change"]["-".join(grades)] += 1
    check(
        sum(tables["sites-artifact"].values()) == 825
        and sum(tables["change"].values()) == 272,
        "inventory",
    )
    return {
        "previous": a["binary"],
        "current": b["binary"],
        "solver": b["solver"],
        "total": b["strata"]["total"],
        "details": dict(tables),
        "delta": delta,
        "missing": missing_positions(store, current),
    }


if __name__ == "__main__":
    result = measure(*(Path(p).resolve() for p in sys.argv[1:4]))
    p = Path(sys.argv[4])
    if "--audit" not in sys.argv:
        write(p, result)
    check(result == read(p), "results")
    print(
        result["delta"],
        result["details"]["change"],
        result["details"]["after-artifact"],
    )
