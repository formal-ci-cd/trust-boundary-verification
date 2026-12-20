"""Check the difference between an existential aggregate and two named questions."""

import sys
from pathlib import Path
from collections import Counter, defaultdict
from single85 import require, read, emit, digest, design


def report(d):
    plan = dict(design())
    counts = defaultdict(Counter)
    for phase in ["pilot", "grid"]:
        folder = d / phase
        rows = read(folder / "rows.json")
        meta = read(folder / "plan.json")
        require(
            {k + "-" + str(j) for k in meta["keys"] for j in range(2)} == rows.keys(),
            "membership",
        )
        if phase == "grid":
            require(set(meta["keys"]) == plan.keys(), "inputs")
        for item, r in rows.items():
            require(r["status"] == "tested" and not r["errors"], "complete")
            k, j = item.split("-")
            x = plan[k]["options"]
            key = x["medium"] + "/" + x["origin"]
            for label in [phase, phase + "/" + key]:
                c = counts[label]
                c["questions"] += 1
                c["target"] += r["expected"] == "reach"
                c["aggregate"] += r["aggregate"] == "reach"
                c["aggregate_only"] += (
                    r["aggregate"] == "reach" and r["expected"] == "unreachable"
                )
                c["target_only"] += (
                    r["aggregate"] == "unreachable" and r["expected"] == "reach"
                )
            require(r["answers"]["ctl"]["status"].startswith("completed-"), "ctl")
            require(
                all(v["target"] == r["expected"] for v in r["answers"].values()),
                "target",
            )
        print(phase, counts[phase])
    records = {
        name: digest(d / name)
        for name in [
            "pilot/rows.json",
            "grid/rows.json",
            "grid/plan.json",
            "pilot/plan.json",
        ]
    }
    emit(
        d / "summary.json", dict(counts=counts, records=records, binary=meta["binary"])
    )


if __name__ == "__main__":
    report(Path(sys.argv[1]))
