from pathlib import Path
import sys
from collections import Counter
from reader137 import digest, read, require, emit, material


def main(d):
    p = d / "plan.json"
    r = d / "all/rows.json"
    require(
        digest(p) == "825435d4bdca1c7a861c126355cc05c7dc6b8abcebaf156b846cd02e1a58f9ca",
        "plan",
    )
    data = read(p)
    require({k: x for k, f, x in material()} == data, "frozen")
    actual = read(r)
    require(actual.keys() == data.keys(), "membership")
    counts = Counter()
    groups = {}
    flips = {}
    for k, x in actual.items():
        g = data[k]
        kind = g["design"]["old"] or "none"
        section = groups.setdefault(kind, Counter())
        counts[x["status"]] += 1
        section["n"] += 1
        if x["status"] not in ("match", "difference"):
            flips[k] = x["status"]
            continue
        left = x["methods"]["backward"]["answer"]
        right = x["methods"]["sat"]["answer"]
        counts["same_solvers"] += left == right
        counts["same_ctl"] += [
            left[n] for n in ("context", "saved", "placed", "right")
        ] == x["ctl"]
        diff = [
            n
            for n, v in g["expected"].items()
            if left[n] != right[n] or (left[n] == "reach") != v
        ]
        require(set(diff) == set(x["difference"]), "mismatch")
        for k2 in diff:
            counts["miss_" + k2] += 1
        section["old_mismatch"] += "old_only" in diff
        for name in left:
            section[name] += left[name] == "reach"
    emit(
        d / "summary.json",
        dict(
            status=counts,
            groups=groups,
            incomplete=flips,
            plan=digest(p),
            rows=digest(r),
        ),
    )
    print(counts)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
