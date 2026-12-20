from pathlib import Path
from collections import Counter
from prior import require, emit, read, digest
import sys


def main(d):
    table = {}
    hashes = {}
    for group, n in [("base", 3744), ("jobs", 3072), ("revision", 384), ("long", 96)]:
        source = d / group / "rows.json"
        hashes[group] = digest(source)
        rows = read(source)
        require(len(rows) == n, "size")
        g = Counter()
        for k, row in rows.items():
            answers = row["outcome"]["answer"]
            require(
                row["match"]
                and all(answers[t] == v for t, v in row["expected"].items()),
                "audit",
            )
            g["n"] += 1
            for term in ["placed", "write", "missing", "unlinked", "wrong_right"]:
                g[term] += answers[term] == "reach"
            g["vacuous"] += answers["placed"] == "unreachable"
            if "swapped" in answers:
                g["alternative"] += 1
                g["alternative_with_placement"] += answers["placed"] == "reach"
                g["distinguished"] += answers["swapped"] == "reach"
                g["alternative_unknown"] += answers["swapped"] == "unknown"
        table[group] = g
    emit(d / "summary.json", dict(groups=table, pins=hashes))
    print(table)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
