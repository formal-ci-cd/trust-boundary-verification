"""Report all 24 trial outcomes, plus any disagreement with the unsliced staged result."""

from pathlib import Path
import sys, itertools, statistics
from collections import Counter
from matched150 import read, require, emit, digest, assess, LIMIT


def summary(d):
    rows = read(d / "rows.json")
    cases = sorted(set(x["case"] for x in rows.values()))
    require(len(cases) == 6 and len(rows) == 24, "size")
    for case in cases:
        subset = [x for x in rows.values() if x["case"] == case]
        require(
            len(set(x["model"] for x in subset)) == 1
            and len(set(x["ref"] for x in subset)) == 1
            and len(subset) == 4,
            "pairing",
        )
    summary = {}
    for method, coi in itertools.product(("ctl", "backward"), (False, True)):
        name = method + ("-coi" if coi else "-full")
        group = {k: rows[f"{k}-{method}-{int(coi)}"] for k in cases}
        complete = {k: v for k, v in group.items() if v["status"] == "complete"}
        observed = [r["seconds"] for r in complete.values()]
        summary[name] = dict(
            completed=len(complete),
            timeouts=[k for k, r in group.items() if r["status"] == "timeout"],
            unknown=[k for k, r in group.items() if r["status"] == "unknown"],
            mismatches=[k for k, r in complete.items() if r["answer"] != r["ref"]],
            peak_MiB=round(max(x["max_rss_mib"] for x in group.values()), 2),
            median_all_finished_seconds=round(statistics.median(observed), 3)
            if len(observed) == 6
            else None,
            max_finished_seconds=round(max(observed), 3) if observed else None,
        )
    result = dict(
        limit=LIMIT, groups=summary, records=digest(d / "rows.json"), trials=rows
    )
    emit(d / "summary.json", result)
    print(summary)


if __name__ == "__main__":
    summary(Path(sys.argv[1]))
