"""Recount the measured helper observations and the contrast with deleting all helpers."""

import sys
from collections import Counter, defaultdict
from statistics import median

from measure488 import (
    PIN,
    SHAPES,
    TOOLS,
    TOTAL,
    D,
    V,
    at,
    batches,
    encode,
    guard,
    load,
    require,
    validate,
)

sys.path.insert(0, str(V / "v483"))
from trial483 import key


def analyze():
    guard()
    rows = {}
    totals = Counter()
    for g in ("pilot", "rest"):
        doc = load(D / (g + ".json.gz"))
        require(doc["registration"] == PIN and doc["tools"] == TOOLS, "source")
        jobs = [item for group in batches(g) for item in group]
        # The compact archive omits the batch wall clock. Only check the sum of individual verify times here.
        verify_seconds = sum(r[12] for r in doc["rows"] if r[3] == "ok") / 1000
        counts, errors = validate({**doc, "seconds": verify_seconds}, jobs)
        require(not errors and dict(counts) == doc["counts"], g)
        totals.update(counts)
        for r in doc["rows"]:
            i, h = r[:2]
            require((i, h) not in rows, "reused")
            rows[i, h] = r
    source = {
        k: r
        for g in ("pilot", "rest")
        for k, r in load(V / f"v483/{g}.json.gz")["rows"].items()
    }
    sizes = defaultdict(list)
    contrasts = Counter()
    examples = {}
    for i in range(TOTAL):
        a = at(i)
        orig = source[key(*a)]["answers"]
        reduced = rows[i, "one"][4]
        full = {rows[i, s][5] for s in SHAPES}
        require(len(full) == 1 and all(rows[i, s][4] == reduced for s in SHAPES), i)
        if orig != reduced:
            contrasts["different"] += 1
            contrasts["fixed" if a[1] == "1" else "free"] += 1
            diff = (
                "primary"
                if orig[2] != reduced[2]
                else "other aggregate"
                if orig[:3] != reduced[:3]
                else "generation"
            )
            contrasts[diff] += 1
            if orig[2] != reduced[2]:
                contrasts[orig[2] + "->" + reduced[2]] += 1
            examples.setdefault(diff, [key(*a), orig, reduced])
        for s in SHAPES:
            r = rows[i, s]
            sizes[len(SHAPES[s])].append(r[12])
    require(len(rows) == 33 * TOTAL and len(source) == TOTAL, "inputs")
    report = {
        "totals": dict(totals),
        "contrasts": dict(contrasts),
        "examples": examples,
        "distinct_models": len({r[6] for r in rows.values()}),
        "summary": {
            str(h): {
                "n": len(elapsed),
                "median_verify_ms": median(elapsed),
                "peak_verify_ms": max(elapsed),
            }
            for h, elapsed in sizes.items()
        },
    }
    return report


if __name__ == "__main__":
    report = analyze()
    path = D / "counts.json"
    if sys.argv[1:] == ["--write"]:
        with path.open("xb") as out:
            out.write(encode(report))
    require(path.read_bytes() == encode(report), "aggregate")
    print(report)
