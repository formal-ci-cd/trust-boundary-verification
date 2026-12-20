"""Aggregate only complete homogeneous stage checks. Never replace an unknown with a previous answer."""

from cli113 import read, emit, digest, require
from pathlib import Path
from collections import Counter
import sys


def main(d):
    pins = {}
    summary = {}
    for section, n in [("base", 3744), ("jobs", 3072), ("revision", 384), ("long", 96)]:
        path = d / section / "rows.json"
        pins[section] = digest(path)
        rows = read(path)
        require(len(rows) == n, "count")
        stats = Counter()
        for k, r in rows.items():
            require(
                read(d / section / k / "record.json")["binary"]
                == "cd8538269eb299ba6f36e4cc26bf6f30ce420c96a9294fd21514ec647bf01119",
                "build",
            )
            stats["targets"] += 1
            stats[r["status"]] += 1
            if r["match"]:
                require(
                    r["status"] == "completed-safety-only" and len(r["answer"]) == 4,
                    "complete",
                )
                stats["agree"] += 1
                for stage, answer in zip(
                    ["origin", "saved", "placed", "write"], r["answer"], strict=True
                ):
                    require(answer in ("reach", "unreachable"), "decoded")
                    stats[stage] += answer == "reach"
            elif r["answer"] == ["unknown"] * 4:
                stats["unknown"] += 1
            else:
                stats["contradiction"] += 1
        summary[section] = dict(stats)
    emit(
        d / "summary.json",
        dict(
            binary="cd8538269eb299ba6f36e4cc26bf6f30ce420c96a9294fd21514ec647bf01119",
            groups=summary,
            pins=pins,
        ),
    )
    print(summary)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
