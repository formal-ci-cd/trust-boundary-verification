"""Distinguish a queue that did not start from a solver timeout and a verdict."""

import sys
from collections import Counter
from pathlib import Path

P = Path(__file__).resolve().parent
V = P.parent
sys.path.insert(0, str(V / "v261"))
from audit261 import read, require, score


def status(row):
    return row.get("unknown", "complete")


def main(path):
    a = read((V / "v261/results.json").read_bytes())
    b = read(path.read_bytes())
    require(
        a["meta"] == b["meta"]
        and a["pin"] == b["pin"]
        and a["rows"].keys() == b["rows"].keys(),
        "tools",
    )
    counts = Counter()
    by_size = Counter()
    for raw in (a, b):
        score(raw)
    for k, x in a["rows"].items():
        y = b["rows"][k]
        require(x["model"] == y["model"] and x["probe"] == y["probe"], k)
        n, writers, _ = k.split("-")
        size = int(n) + int(writers)
        for mode, v in enumerate((x, y)):
            require(status(v) in ("complete", "not-started", "timeout"), k)
            require(("ms" in v) == (status(v) != "not-started"), k)
            require(("answers" in v) == (status(v) == "complete"), k)
            if status(v) == "not-started":
                require(not ({"limit", "rss", "log"} & v.keys()), k)
            else:
                require(
                    0 < v["limit"] <= 3000 and v["rss"] > 0 and len(v["log"]) == 64, k
                )
            by_size[size, mode, status(v)] += 1
        if "answers" in x and "answers" in y:
            require(x["answers"] == y["answers"], k)
        counts[status(x), status(y)] += 1
    print("producers, large-first / small-first (complete, timeout, not started)")
    for size in range(1, 11):
        groups = [
            tuple(
                by_size[size, mode, label]
                for label in ("complete", "timeout", "not-started")
            )
            for mode in range(2)
        ]
        require(all(sum(g) == 2 * size for g in groups), size)
        print(size, *groups)
    print("old -> new", sorted(counts.items()))
    print(
        "completed in at least one dynamic forward run",
        sum(n for pair, n in counts.items() if "complete" in pair),
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else P / "results.json")
