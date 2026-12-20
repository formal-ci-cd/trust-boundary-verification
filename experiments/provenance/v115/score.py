from long115 import read, require, digest, emit
from pathlib import Path
from collections import defaultdict, Counter
import sys


def main(d):
    plan = read(d / "grid/cases.json")
    rows = read(d / "grid/rows.json")
    require(len(rows) == 36 and rows.keys() == plan.keys(), "inputs")
    stats = defaultdict(Counter)
    timing = {}
    missing = {}
    for k, r in rows.items():
        rec = read(d / "grid" / k / "check/record.json")
        require(
            digest(d / "grid" / k / "pair.smv") == r["model"]
            and rec["binary"]
            == "cd8538269eb299ba6f36e4cc26bf6f30ce420c96a9294fd21514ec647bf01119",
            "archive",
        )
        timing[k] = round(r["ms"] / 1000, 3)
        for label in [
            "all",
            k.split("-")[0],
            "assumed" if plan[k]["assumed"] else "cache",
        ]:
            z = stats[label]
            z["inputs"] += 1
            z[r["status"]] += 1
            if r["match"]:
                require(
                    r["answer"] == plan[k]["prior"]
                    and r["status"] == "completed-safety-only",
                    "valid",
                )
                z["agree"] += 1
                for s, x in zip(
                    ["origin", "saved", "placed", "write"], r["answer"], strict=True
                ):
                    z[s] += x == "reach"
            elif r["answer"] == ["unknown"] * 4:
                z["undecided"] += 1
                missing[k] = r["status"]
            else:
                z["contradiction"] += 1
    emit(
        d / "summary.json",
        dict(
            plan=digest(d / "grid/cases.json"),
            rows=digest(d / "grid/rows.json"),
            stats=stats,
            undecided=missing,
            seconds=timing,
        ),
    )
    print(stats["all"])


if __name__ == "__main__":
    main(Path(sys.argv[1]))
