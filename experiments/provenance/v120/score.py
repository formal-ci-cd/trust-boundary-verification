"""Record the explicit path contrast without modifying the previous rejection counts."""

from retest import read, emit, digest, require
from pathlib import Path
from collections import Counter
import sys


def main(d, r):
    summary = {}
    for name in ("present", "absent", "literal", "no_literal"):
        src = d / name / "rows.json"
        rows = read(src)
        require(len(rows) == (7200 if name == "present" else 256), "cohort")
        g = Counter()
        for k, row in rows.items():
            g[row["status"]] += 1
            if name == "no_literal":
                require(
                    row["status"] == "match"
                    and row["full"] == row["fast"]["answer"] == r[k]["stages"],
                    "local",
                )
                require("observed-member-path" in row["diagnostics"], "observation")
                g["aggregate"] += row["ctl"]["answer"] == "reach"
                g["subject"] += row["full"][2] == "reach"
            else:
                require(row["status"] == "identical", "old")
        summary[name] = dict(results=g, table=digest(src))
    emit(d / "summary.json", summary)
    print(summary["no_literal"])


if __name__ == "__main__":
    main(Path(sys.argv[1]), read(Path(sys.argv[2]) / "no_literal.json"))
