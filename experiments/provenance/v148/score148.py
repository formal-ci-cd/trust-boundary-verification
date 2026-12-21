"""Verify the abbreviated recipe and report each arm without treating missing answers as negatives."""

from pathlib import Path
import sys
from collections import Counter
from nofsm148 import read, emit, require, digest, LIMIT


def summarize(d):
    rows = read(d / "rows.json")
    require(
        len(rows) == 6
        and all(v["reference"] in ("reach", "unreachable") for v in rows.values()),
        "count",
    )
    details = {}
    for k, x in rows.items():
        r = read(d / k / "record.json")
        require(
            digest(d / k / "result.log") == r["log"] == x["log"]
            and r["limit"] == LIMIT
            and r["model"] == x["model"],
            "record",
        )
        require((x["status"] == "complete") == (x["answer"] != "unknown"), "status")
        details[k] = dict(
            **x, seconds=round(x["ms"] / 1000, 3), MiB=round(x["rss"] / (1 << 20), 2)
        )
    report = dict(
        rows=digest(d / "rows.json"),
        limit=LIMIT,
        states=Counter(v["status"] for v in rows.values()),
        mismatches=[
            k
            for k, v in rows.items()
            if v["answer"] != "unknown" and v["answer"] != v["reference"]
        ],
        details=details,
    )
    emit(d / "summary.json", report)
    print(report["states"], report["mismatches"])


if __name__ == "__main__":
    summarize(Path(sys.argv[1]))
