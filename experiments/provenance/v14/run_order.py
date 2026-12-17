"""Compare both tagged logs, even for cases where neither search finished."""

import json
import sys
from collections import Counter
from pathlib import Path

from resolve import check, data, read, sha


def run(d):
    tables = []
    for folder in (d / "share", d / "reverse"):
        ids = list(map(int, (folder / "order").read_text().split()))
        check(sorted(ids) == list(range(176)), "coverage")
        result = read(folder / "answers.json")
        check(set(map(int, result)) == set(ids), "ids")
        for n, raw, meta in data(folder, ids):
            row = result[str(n)]
            check(meta.items() <= row.items() and row["status"] in ("present", "unknown"), "raw")
            check(meta["exit"] != 124 or meta["elapsed_ms"] >= 104000, "shortened")
            if row["status"] == "present":
                check(meta["exit"] == 0 and b"v3_received = TRUE" in raw, "unsubstantiated")
        stats = read(folder / "summary.json")
        check(
            stats["logs"] == sha(folder / "traces.tgz")
            and stats["inputs"] == sha(folder / "SHA256SUMS"),
            "inputs",
        )
        patterns = [
            "".join("1" if result[str(i + j)]["status"] == "present" else "0" for j in range(2))
            for i in range(0, 176, 2)
        ]
        check(Counter(patterns) == stats["patterns"], "accounting")
        tables.append((ids, patterns))
    a, b = tables
    check(all(x == y ^ 1 for x, y in zip(a[0], b[0], strict=True)), "not opposite")
    for n in a[0]:
        for ext in ("smv", "in"):
            check(sha(d / "share" / f"{n}.{ext}") == sha(d / "reverse" / f"{n}.{ext}"), "identity")
    delta = Counter(x + " -> " + y for x, y in zip(a[1], b[1], strict=True))
    counts = {
        "transitions": delta,
        "union_changed": sum((x == "00") != (y == "00") for x, y in zip(a[1], b[1], strict=True)),
        "both_runs_answered": sum(x != "00" and y != "00" for x, y in zip(a[1], b[1], strict=True)),
    }
    print(counts)
    (d / "order-check.json").write_text(json.dumps(counts, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    run(Path(sys.argv[1]))
