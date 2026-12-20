from pathlib import Path
from collections import Counter
from statistics import median
from totality import read, require, digest, emit
import sys


def main(d):
    rows = read(d / "grid/rows.json")
    require(
        len(rows) == 96
        and all(
            v["idle"]["status"] == "total" and v["negative"]["status"] == "blocked"
            for v in rows.values()
        ),
        "controls",
    )
    times = [v["idle"]["ms"] / 1000 for v in rows.values()]
    emit(
        d / "summary.json",
        dict(
            archive=digest(d / "grid/rows.json"),
            checks=len(rows),
            negative_controls=len(rows),
            model_sizes=Counter(str(v["n"]) for v in rows.values()),
            max_s=round(max(times), 3),
            median_s=round(median(times), 3),
        ),
    )
    print(read(d / "summary.json"))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
