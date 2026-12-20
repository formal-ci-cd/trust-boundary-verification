"""Pair rows, retaining missing observations as a third outcome in every table."""

from collections import Counter
from pathlib import Path
import sys
from recheck import sha, read, V, require, check
from evaluate import emit


def main(d, p):
    prev = read(V / "v75/summary.json")
    previous = p / "grid75/results.json"
    src = p / "input75/plan.json"
    require(sha(src) == check.PIN and sha(previous) == prev["base"]["table"], "prior")
    old = read(previous)
    finite = d / "eval/finite/grid75/results.json"
    table = d / "eval/valuation/grid75.json"
    summary = read(d / "summary.json")
    require(
        sha(finite) == summary["finite"]["series"]["grid75"]["table"]
        and sha(table) == summary["valuation"]["grid75"]["digest"],
        "results",
    )
    raw, rows, plan = map(read, [finite, table, src])
    require(
        plan.keys() == rows.keys() == old["owners"].keys() == raw["owners"].keys(),
        "keys",
    )
    cells = Counter()
    delta = Counter()
    missing = []
    for k, v in plan.items():
        prior = old["rows"][old["owners"][k]]["sat"].get("l2", "unexpressible")
        trial = raw["rows"][raw["owners"][k]]["sat"]
        assigned = rows[k]["answers"]
        expect = "reach" if v["expected"]["l2"] else "unreachable"
        now = assigned.get("l2", "unexpressible")
        cells[f"{expect}/{prior}/{now}"] += 1
        delta[trial.get("l2", "unexpressible") + "/" + now] += 1
        if now == "unexpressible":
            require(
                not v["symbolic"] and assigned["transfer"] == "unreachable",
                "missing scope",
            )
            missing.append(k)
        else:
            require(now == expect, "mismatch")
    print(dict(cells), dict(delta))
    emit(
        d / "alignment.json",
        dict(
            expected_previous_assigned=cells,
            existential_assigned=delta,
            missing=missing,
        ),
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
