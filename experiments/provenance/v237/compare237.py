"""Pair identical inputs and keep every timeout separate from missing receipts."""

import sys
from collections import Counter
from pathlib import Path
from statistics import median

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v235"))
from run235 import PIN, TESTS, design, encode, read, require, sha


def data(stage):
    p = V / f"v{stage}"
    meta = read((p / "meta.json").read_bytes())
    rows = read((p / "results.json").read_bytes())
    ref = design()
    require(
        meta["registry"] == PIN == sha(encode(ref)) and rows.keys() == ref.keys(),
        "design",
    )
    for k, r in rows.items():
        require(r["checks"].keys() == TESTS.keys() and r["variables"] > 0, k)
        for n, v in r["checks"].items():
            require(
                0 < v["limit"] <= TESTS[n][1]
                and len(v["log"]) == 64
                and len(v["stdout"]) == 64,
                "record",
            )
            if v["answer"] is None:
                require(
                    v["exit"] != 0 and not v["status"].startswith("completed"),
                    "unknown",
                )
            else:
                require(
                    type(v["answer"]) is bool
                    and v["exit"] == 0
                    and not v["timeout"]
                    and v["status"] == "completed-with-unknown-coverage"
                    and v["domain"] >= 0
                    and v["query"] >= 0,
                    "verdict",
                )
    return rows, meta


def report(stage):
    ref = design()
    rows, _ = data(stage)
    out = {}
    for n in TESTS:
        stats = Counter()
        durations = []
        for k, r in rows.items():
            v = r["checks"][n]
            if v["answer"] is None:
                stats[v["status"]] += 1
                continue
            t = v["elapsed_ms"] / 1000
            durations.append(t)
            stats["matched"] += v["answer"] == ref[k]["expected"][n]
            stats["disagreement"] += v["answer"] != ref[k]["expected"][n]
            stats["positive"] += v["answer"]
            stats["under_900"] += t <= 900
        out[n] = {
            **stats,
            "completed": len(durations),
            "max_s": round(max(durations), 2),
            "median_s": round(median(durations), 2),
        }
    return out


def compare():
    a, ma = data(235)
    b, mb = data(237)
    require(ma["solver"] == mb["solver"], "solver")
    times = {n: [] for n in TESTS}
    stats = {n: Counter() for n in TESTS}
    for k, r in a.items():
        require(
            all(r[s] == b[k][s] for s in ("map", "smv", "variables")), "binary drift"
        )
        for n, x in r["checks"].items():
            y = b[k]["checks"][n]
            c = stats[n]
            c["both"] += x["answer"] is not None and y["answer"] is not None
            c["forward_only"] += x["answer"] is None and y["answer"] is not None
            c["old_only"] += x["answer"] is not None and y["answer"] is None
            c["neither"] += x["answer"] is None and y["answer"] is None
            if x["answer"] is not None and y["answer"] is not None:
                c["different"] += x["answer"] != y["answer"]
                c["forward_faster"] += x["elapsed_ms"] > y["elapsed_ms"]
                times[n].append(x["elapsed_ms"] / y["elapsed_ms"])
    return {
        n: {**s, "median_ratio": round(median(times[n]), 3)} for n, s in stats.items()
    }


if __name__ == "__main__":
    print("forward", report(237))
    if "--paired" in sys.argv:
        print("without", report(235))
        print("paired", compare())
