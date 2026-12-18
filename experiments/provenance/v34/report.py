"""Aggregate paired time budgets separately from any longer follow-up."""

import argparse
import sys
from collections import Counter
from pathlib import Path
from statistics import median

from constant import HERE, METHODS, read, require, write

sys.path.insert(0, str(HERE.parent / "v18"))
from cohort import digest


def combine(folder):
    data = [
        read(folder / name / "summary.json")
        for name in ["first", "repeat2", "repeat3", "repeat4"]
    ]
    require(len({q["solver"] for q in data}) == 1, "solver")
    pins = read(HERE / "model-pins.json")
    records = {}
    aggregates = {}
    extra = []
    for key in pins:
        trials = [x["runs"][key] for x in data]
        require(
            Counter(t["order"][0] for t in trials) == {"baseline": 2, "constant": 2},
            "order",
        )
        expected = {
            "initial": "reach",
            "both": "reach",
            "single": "reach" if key.startswith("per-") else "unreachable",
        }
        item = {}
        for variant in ["baseline", "constant"]:
            for solver in METHODS:
                label = variant + "_" + solver
                rows = [t[variant][solver] for t in trials]
                require(
                    all(
                        x["result"] == expected
                        or (x["timeout"] and set(x["result"].values()) == {"unknown"})
                        for x in rows
                    ),
                    key,
                )
                item[label] = [
                    {f: x[f] for f in ("timeout", "elapsed_ms", "rss")} for x in rows
                ]
                aggregates.setdefault(label, []).extend(rows)
        records[key] = item
    for q in data:
        extra.append(q["long"])
    counts = {}
    for label, runs in aggregates.items():
        require(len(runs) == 96, "runs")
        counts[label] = {
            "completed": sum(not x["timeout"] for x in runs),
            "timeout": sum(x["timeout"] for x in runs),
            "median_budget_used_ms": median(x["elapsed_ms"] for x in runs),
            "peak_process_bytes": max(x["rss"] for x in runs),
        }
    return {
        "aggregate": counts,
        "timings": records,
        "extensions": extra,
        "solver": data[0]["solver"],
        "evidence": [
            digest(folder / n / "summary.json")
            for n in ["first", "repeat2", "repeat3", "repeat4"]
        ],
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    a = p.parse_args()
    result = combine(a.root)
    write(a.output, result)
    print(result["aggregate"])
