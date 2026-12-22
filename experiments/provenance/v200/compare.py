"""Tie every retry to the censored row and compare with the separate fast modes."""

import json
import sys
from collections import Counter
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v194"))
from factor import PINS, design, need, read
from scaling189 import dump


def compare(data):
    prev = read(V / "v201/long.json")
    pin, sizes = PINS["long"]
    first = prev["first"]
    missing = {k for k, v in first.items() if v["full"]["status"] == "timeout"}
    p = data["plan"]
    need(
        p["pin"] == pin
        and p["limit"] == 12600
        and p["binary"] == prev["meta"]["binary"]
        and p["solver"] == prev["meta"]["solver"],
        "experiment identity",
    )
    need(
        len(missing) == len(p["keys"]) == 15
        and missing == set(p["keys"]) == data["results"].keys(),
        "retry membership",
    )
    summary = Counter()
    by_size = {}
    times = []
    censored = []
    for k, row in sorted(data["results"].items()):
        old = first[k]
        need(
            old["probe"]
            == row["probe"]
            == prev["factor"][k]["probe"]
            == prev["recheck"][k]["probe"],
            "model",
        )
        need(
            old["full"]["log"] == row["prior_log"] and old["totality"] == "total",
            "initial trial",
        )
        s = row["status"]
        summary[s] += 1
        by_size.setdefault(k[:3], Counter())[s] += 1
        if s == "ok":
            values = row["answers"]
            require = design(sizes)[k]["expected"]
            need(
                values
                == require
                == prev["factor"][k]["df"]["answers"]
                == prev["recheck"][k]["coi"]["answers"]
                and not row["mismatch"],
                "answer",
            )
            times.append(row["ms"])
        else:
            need(
                s == "timeout" and row["answers"] is None and row["ms"] >= 12600 * 1000,
                "unexpected incomplete",
            )
            censored.append(k)
    baseline = read(V / "v201/summary.json")["totals"]
    n = baseline["ok"] + summary["ok"]
    return {
        "baseline": baseline,
        "retry": summary,
        "by_size": by_size,
        "censored": censored,
        "cumulative_completed": n,
        "comparable_queries": 8 * n,
        "answered_min_seconds": min(times) / 1000,
        "answered_max_seconds": max(times) / 1000,
        "peak_mib": max(r["rss"] for r in data["results"].values()) / (2**20),
    }


def main():
    dest = Path(__file__).parent
    if len(sys.argv) > 1:
        root = Path(sys.argv[1])
        data = {k: read(root / (k + ".json")) for k in ("plan", "results")}
        report = compare(data)
        if "--record" in sys.argv:
            dump(dest / "trials.json", data)
            dump(dest / "summary.json", report)
        need(read(dest / "trials.json") == data, "ledger")
    out = compare(read(dest / "trials.json"))
    need(out == read(dest / "summary.json"), "summary")
    print(json.dumps(out))


if __name__ == "__main__":
    main()
