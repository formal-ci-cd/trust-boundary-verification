"""Only complete, agreeing and total pairs can enter the speed ratio."""

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from statistics import median

PIN = "c4a64cb2d4fe63c6e5e5aa84476fe9ac68718ba08bcdc1ce60560d4095f9171e"


def require(p):
    if not p:
        raise ValueError("inconsistent results")


def raw(p):
    def unique(pairs):
        data = dict(pairs)
        require(len(pairs) == len(data))
        return data

    return json.loads(p.read_bytes(), object_pairs_hook=unique)


def report(rows):
    counts = Counter()
    pairs = []
    failures = {}
    for k, r in rows.items():
        counts["cases"] += 1
        counts["expected_p2"] += int(r["expected"][2])
        counts["totality_" + r["totality"]] += 1
        order = "full_first" if int(r["model"][0], 16) % 2 else "coi_first"
        counts[order] += 1
        for mode in ["full", "coi"]:
            x = r[mode]
            status = x["status"]
            require(status in ("ok", "timeout", "invalid") and x["ms"] > 0)
            counts[mode + "_" + status] += 1
            if status == "ok":
                require(x["answer"] in ("0000", "1000", "1100", "1110", "1111"))
                counts[mode + "_p2"] += int(x["answer"][2])
                counts[mode + "_mismatch"] += x["answer"] != r["expected"]
            else:
                require(x["answer"] == "unknown")
        a, b = r["full"], r["coi"]
        if (
            r["totality"] == "total"
            and a["status"] == b["status"] == "ok"
            and a["answer"] == b["answer"]
        ):
            pairs.append((a, b))
        else:
            failures[k] = [a["answer"], b["answer"], r["totality"]]
        if a["status"] == b["status"] == "ok" and a["answer"] != b["answer"]:
            counts["disagreement"] += 1
    ratios = [a["ms"] / b["ms"] for a, b in pairs]
    out = {"counts": counts, "paired": len(pairs), "excluded": failures}
    if pairs:
        out.update(
            ratio_median=median(ratios),
            ratio_range=[min(ratios), max(ratios)],
            coi_slower=sum(x < 1 for x in ratios),
        )
        for i, mode in enumerate(("full", "coi")):
            out[mode] = {
                "median_ms": median(p[i]["ms"] for p in pairs),
                "max_ms": max(p[i]["ms"] for p in pairs),
                "peak_bytes": max(p[i]["rss"] for p in pairs),
            }
    return out


def main(d):
    p = d / "plan.json"
    plan = raw(p)
    data = raw(d / "results.json")
    require(
        data["limit"] == 900
        and hashlib.sha256(p.read_bytes()).hexdigest() == data["plan"] == PIN
    )
    rows = data["rows"]
    require(len(rows) == 132 and rows.keys() == plan.keys())
    for k, r in rows.items():
        require(
            r["expected"] == plan[k]["expected"] and r["family"] == plan[k]["family"]
        )
    out = {
        name: report({k: r for k, r in rows.items() if r["family"] == name})
        for name in ["two", "four"]
    }
    print(out)
    path = d / "summary.json"
    if path.exists():
        require(raw(path) == out)
    else:
        with path.open("x") as f:
            json.dump(out, f, indent=2, sort_keys=True)
            f.write("\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
