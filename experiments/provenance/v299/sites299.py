"""Measure matched-site changes against the original registry, not security findings."""

import csv
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v270"), str(V / "v72")]
from audit import keys
from strata import (
    best,
    calculate,
    check,
    digest,
    group,
    layer,
    read,
    scores,
    target,
    write,
)


def indices(c, base, rows, k, ops):
    arm = best(rows[k])
    row = rows[k][arm]
    sub = base / k / arm
    if row["status"] != "flat":
        return arm, ["rejected"] * len(ops), set(), set()
    p = sub / "model.smv.map.json"
    check(digest(p) == row["mapping"], "map")
    data = read(p)
    symbolic = set()
    for job in data["ir"]["jobs"]:
        for step in job["steps"]:
            if step.get("path_inputs"):
                source = step["source"].removeprefix(str(sub) + "/").removeprefix("./")
                symbolic.add(re.sub(r"（caller [^）]*）(?=\.steps\[)", "", source))
    return (
        arm,
        scores(c, ops, sub, True),
        symbolic,
        {e["code"] for e in data["ir"]["diagnostics"]},
    )


def study(store, old, new):
    before = calculate(store, old)
    after = calculate(store, new)
    check(before == read(V / "v275/strata.json"), "original")
    for key in ["root_identities", "solver", "occurrences", "distinct_positions"]:
        check(before[key] == after[key], key)
    a, b = [read(d / "results.json") for d in (old, new)]
    with (store / "index.csv").open() as f:
        index = {r["key"]: r for r in csv.DictReader(f)}
    transitions = defaultdict(Counter)
    roots = defaultdict(Counter)
    deltas = Counter()
    arms = Counter()
    counts = defaultdict(Counter)
    diagnostics = Counter()
    for k, g in read(store / "resolved.json").items():
        ops = [e for e in g["edges"] if target(e)]
        if not ops:
            continue
        left, x, _, _ = indices(g, old, a, k, ops)
        right, y, symbolic, codes = indices(g, new, b, k, ops)
        arms[left + "-" + right] += 1
        if x != y:
            diagnostics.update(
                codes
                & {
                    "producer-path-assumption",
                    "external-path-assumption",
                    "artifact-name-composition",
                    "artifact-format",
                    "cache-selector-domain",
                    "raw-artifact-single-file",
                }
            )
        for e, i, j in zip(ops, x, y, strict=True):
            if i == j:
                continue
            cat = e["ref"].lower().split("@")[0]
            transitions[layer(g, e) + "/" + cat][i + "-" + j] += 1
            deltas["changed_sites"] += 1
            if any(a0 in symbolic for a0 in keys(g, e)):
                deltas["changed_with_path_input"] += 1
        for family, flag in [("artifact", False), ("cache", True), ("union", None)]:
            points = [
                i
                for i, e in enumerate(ops)
                if flag is None or flag == e["ref"].lower().startswith("actions/cache")
            ]
            if not points:
                continue
            src, dst = [group([v[i] for i in points]) for v in (x, y)]
            roots[family][src + "-" + dst] += 1
            summary = counts[family]
            summary["n"] += 1
            summary[dst] += 1
            if dst == "complete":
                summary["gap"] += any(
                    int(index[k][s]) for s in ("workflow_gaps", "action_gaps")
                )
    check(
        counts["artifact"]["n"] == 272
        and counts["cache"]["n"] == 214
        and counts["union"]["n"] == 396,
        "scope",
    )
    return {
        "previous": before["binary"],
        "now": after["binary"],
        "solver": after["solver"],
        "all": after["strata"]["total"],
        "arms": arms,
        "by_root": dict(roots),
        "changed_sites": dict(transitions),
        "counts": dict(counts),
        "deltas": deltas,
        "diagnostics_on_changed_roots": diagnostics,
    }


if __name__ == "__main__":
    result = study(*(Path(p).resolve() for p in sys.argv[1:4]))
    path = Path(sys.argv[4])
    if "--audit" not in sys.argv:
        write(path, result)
    check(read(path) == result, "totals")
    print(result["counts"], result["changed_sites"])
