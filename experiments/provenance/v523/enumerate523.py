"""Compute all continuations with an explicit sender graph before loading solver traces."""

import gzip
import json
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / "v517"), str(V / "v519")]
from check517 import reachable
from recover519 import canonical, encode, load, panel, require


def job(t):
    name, (e, f, *_) = t
    return name, sorted(reachable(4, e, f))


def compute(workers):
    if workers == 1:
        return dict(map(job, panel().items()))
    with ProcessPoolExecutor(workers) as pool:
        return dict(pool.map(job, panel().items(), chunksize=2))


def check(rows):
    sys.path.insert(0, str(V / "v521"))
    from filter521 import check as validate
    from filter521 import ref
    from threshold516 import names, plain

    # Enumerate ordered c choices first. The two incidence directions are not interchangeable.
    orbits = Counter(canonical(e) for e in product(range(16), repeat=4))
    require(len(orbits) == 317 and sum(orbits.values()) == 65536, "partition")
    require(rows.keys() == panel().keys(), "scope")
    totals = Counter()
    recovered = {}
    for g in ("ten", "large"):
        doc = load(V / f"v521/{g}.json.gz")
        require(not validate(g, doc)["unknown"], g)
        for n, r in doc["rows"].items():
            e, f, _, _, weight = panel()[n]
            require(orbits[e] == weight, n)
            triples = {tuple(v) for v in rows[n]}
            require([list(x) for x in sorted(triples)] == rows[n], n)
            actual = {q: (s, p, m) in triples for q, s, p, m in names(4)}
            for m in range(8):
                actual[plain(m)] = any(end == m for _, _, end in triples)
            require(
                "".join(str(int(actual[q])) for q in sorted(actual)) == r["positive"], n
            )
            h = ref.decode(actual)
            require(h == ref.minimal(e), n)
            recovered[n] = f, h, r["positive"]
            totals.update(
                settings=1,
                truths=len(actual),
                positive=sum(actual.values()),
                conditional=len(triples),
            )
    ref.summarize(recovered)
    for policy in (False, True):
        profiles = [r for n, r in rows.items() if panel()[n][1] == policy]
        print(
            "fixed",
            policy,
            "without S,p",
            len({frozenset(m for _, _, m in r) for r in profiles}),
            "with p",
            len({frozenset((p, m) for _, p, m in r) for r in profiles}),
            "minimum",
            Counter(
                min((p for _, p, m in v if m == 1), default=None) for v in profiles
            ),
        )
    print(totals)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check(load(D / "rows.json.gz"))
    elif sys.argv[1:] == ["--recompute"]:
        require(json.loads(encode(compute(1))) == load(D / "rows.json.gz"), "mismatch")
    else:
        root, count = sys.argv[1:]
        p = Path(root) / "rows.json.gz"
        with p.open("xb") as f:
            f.write(gzip.compress(encode(compute(int(count))), mtime=0))
        check(load(p))
