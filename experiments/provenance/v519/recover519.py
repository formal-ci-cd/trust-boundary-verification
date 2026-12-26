"""Hold out all four-by-four bipartite shapes. Reconstruct minimal dependencies from answers."""

import gzip
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import cache
from itertools import combinations_with_replacement, permutations
from math import factorial, prod
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v516"))
from threshold516 import (
    check_layout,
    encode,
    expected,
    inputs,
    measure,
    pack,
    read,
    require,
    sha,
    signature,
    tools,
)


@cache
def permutations4():
    return [
        [sum((m >> i & 1) << j for i, j in enumerate(order)) for m in range(16)]
        for order in permutations(range(4))
    ]


def canonical(e):
    return min(tuple(sorted(p[m] for m in e)) for p in permutations4())


@cache
def panel():
    weights = Counter()
    count = Counter()
    for e in combinations_with_replacement(range(16), 4):
        rep = canonical(e)
        weights[rep] += factorial(4) // prod(factorial(n) for n in Counter(e).values())
        count[rep] += 1
    require(
        len(count) == 317
        and sum(count.values()) == 3876
        and sum(weights.values()) == 65536,
        "orbits",
    )
    pilots = {
        canonical(e)
        for e in [(0,) * 4, (1,) * 4, (1, 2, 4, 8), (3, 3, 12, 12), (15,) * 4]
    }
    require(len(pilots) == 5 and pilots <= weights.keys(), "pilot")
    return {
        "".join(format(i, "x") for i in rep) + ("-always" if fixed else "-free"): (
            rep,
            fixed,
            "pilot" if rep in pilots else "rest",
            count[rep],
            weights[rep],
        )
        for rep in sorted(weights)
        for fixed in (True, False)
    }


def registration():
    return {
        "tools": tools(),
        "plan": sha((D / "plan.md").read_bytes()),
        "items": {
            n: [g, c, w, signature(inputs(e, f)), pack(expected(e, f))]
            for n, (e, f, g, c, w) in panel().items()
        },
    }


def minimal(family):
    return tuple(
        sorted(x for x in set(family) if not any(y != x and y & x == y for y in family))
    )


def decode(a):
    enabled = {15}
    for s in range(15):
        n = 4 - s.bit_count()
        row = [a[f"joint_{s}_{n}_{m}"] for m in range(8)]
        require(sum(row) == 1, "unique endpoint set on saturated entries")
        if not row[1]:
            enabled.add(s)
    return minimal(enabled)


def group(g):
    require(g in ("pilot", "rest"), g)
    return {n: (e, fixed) for n, (e, fixed, x, _, _) in panel().items() if x == g}


def load(p):
    return read(gzip.decompress(p.read_bytes()))


@cache
def registered():
    r = load(D / "expected.json.gz")
    require(registration() == r, "registration")
    return r["items"]


def check(g, doc):
    cohort = group(g)
    require(doc["tools"] == tools() and doc["rows"].keys() == cohort.keys(), g)
    counts = Counter()
    tables = {}
    for name, (e, fixed) in cohort.items():
        r = doc["rows"][name]
        _, _, _, inp, q = registered()[name]
        require(
            inp == r["inputs"]
            and r["elapsed_ms"] > 0
            and r["rss_bytes"] > 0
            and all(
                len(bytes.fromhex(r[t])) == 32
                for t in ("raw", "model", "mapping", "solver", "log")
            ),
            name,
        )
        check_layout(r, "layout")
        if "unknown" in r:
            require("positive" not in r and (r["timeout"] or r["exit"]), name)
            counts[r["unknown"]] += 1
            continue
        a = r["positive"]
        require(
            not r["timeout"]
            and not r["exit"]
            and len(q) == len(a) == 648
            and set(a) <= {"0", "1"},
            name,
        )
        truth = {
            n: x == "1" for n, x in zip(sorted(expected(e, fixed)), a, strict=True)
        }
        recovered = decode(truth)
        h = minimal(e)
        counts.update(
            complete=1,
            answers=len(a),
            positive=sum(truth.values()),
            different=sum(x != y for x, y in zip(a, q, strict=True)),
            wrong=int(h != recovered),
        )
        tables[name] = fixed, h, a
    print(g, counts, flush=True)
    require(not counts["wrong"] and not counts["different"], g)
    if g == "pilot":
        require(counts["complete"] == 10, g)
    return tables


def summarize(rows):
    for policy in [False, True]:
        t = [(h, a) for f, h, a in rows.values() if f == policy]
        require(
            len(set(t)) == len({h for h, _ in t}) == len({a for _, a in t}),
            "bijective",
        )
        print(
            "fixed",
            policy,
            "complete",
            len(t),
            "labeled profiles",
            len(set(t)),
            "up to relabeling",
            len({canonical(h) for h, _ in t}),
            "repeated profiles",
            sum(v > 1 for v in Counter(t).values()),
        )


def run(work, b, g, audit):
    resource.setrlimit(resource.RLIMIT_AS, (6 << 30, 6 << 30))
    require(
        [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))] == tools()
        and registered(),
        "pin",
    )
    if g == "rest":
        check("pilot", load(work / "pilot/results.json.gz"))
    d = work / g
    if not audit:
        d.mkdir()
    rows = {}
    with ThreadPoolExecutor(28 if g == "rest" else 10) as pool:
        tasks = {
            pool.submit(measure, d, b, name, args, audit, limit=900): name
            for name, args in group(g).items()
        }
        for future in as_completed(tasks):
            key = tasks[future]
            r = rows[key] = future.result()
            if g == "pilot" or len(rows) % 80 == 0 or "unknown" in r:
                print(
                    len(rows),
                    key,
                    r.get("unknown", "ok"),
                    r["elapsed_ms"],
                    r["rss_bytes"],
                    flush=True,
                )
    doc = {"tools": tools(), "rows": rows}
    p = d / "results.json.gz"
    if not audit:
        with p.open("xb") as f:
            f.write(gzip.compress(encode(doc), mtime=0))
    require(load(p) == doc, "audit")
    check(g, doc)


if __name__ == "__main__":
    if sys.argv[1:] == ["--register"]:
        with (D / "expected.json.gz").open("xb") as f:
            f.write(gzip.compress(encode(registration()), mtime=0))
    elif len(sys.argv) == 1:
        summarize(
            {
                n: r
                for g in ("pilot", "rest")
                for n, r in check(g, load(D / (g + ".json.gz"))).items()
            }
        )
    else:
        w, b, g, *extra = sys.argv[1:]
        require(extra in ([], ["--audit"]), "flags")
        run(Path(w), Path(b).resolve(), g, bool(extra))
