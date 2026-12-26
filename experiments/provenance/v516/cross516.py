"""Compare the independently enumerated state graph and the admitted NuSMV rows."""

import sys
from collections import Counter, defaultdict

from threshold516 import D, V, cases, check, names, plain, read, require

sys.path.insert(0, str(V / "v517"))
import check517


def cross():
    stored = [read(line) for line in (V / "v517/rows.jsonl").read_bytes().splitlines()]
    require(
        len(stored) == 260
        and read((V / "v517/counts.json").read_bytes()) == check517.verify(),
        "total",
    )
    ref = {}
    for k, edges, fixed, rows in stored:
        e = tuple(edges)
        actual = check517.reachable(k, e, fixed)
        require(
            [list(x) for x in sorted(actual)] == rows and (e, fixed) not in ref, "graph"
        )
        ref[e, fixed] = actual
    totals = Counter()
    for g in ("pilot", "rest"):
        r = read((D / f"{g}.json").read_bytes())
        q = check(g, r)
        require(
            q["complete"] == len(cases(g)) and not q["different"] and not q["unknown"],
            g,
        )
        levels = defaultdict(set)
        minimum = Counter()
        for n, (e, fixed) in cases(g).items():
            k = len(e)
            val = r["rows"][n]["positive"]
            triples = ref.pop((e, fixed))
            truth = {name: (s, p, m) in triples for name, s, p, m in names(k)}
            truth.update({plain(i): i in {m for _, _, m in triples} for i in range(8)})
            require(val == "".join(str(int(truth[name])) for name in sorted(truth)), n)
            grains = [
                {m for s, p, m in triples},
                {(p, m) for s, p, m in triples},
                triples,
            ]
            for i, table in enumerate(grains):
                levels[fixed, i].add(frozenset(table))
            minimum[fixed, min((p for s, p, m in triples if m == 1), default=None)] += 1
            totals.update(
                complete=1,
                answers=len(val),
                positive=val.count("1"),
                conditional=len(triples),
            )
        print(g, sorted((k, len(v)) for k, v in levels.items()), minimum)
    require(not ref, "full support")
    print(totals)


def exclude():
    a = read((D / "rejected.json").read_bytes())
    b = read((D / "pilot.json").read_bytes())
    require(
        a["tools"] == b["tools"] and a["rows"].keys() == b["rows"].keys(),
        "rejection ledger",
    )
    for name, old in a["rows"].items():
        r = b["rows"][name]
        require(
            all(old[j] == r[j] for j in ("inputs", "layout", "raw"))
            and old["model"] != r["model"]
            and old["mapping"] != r["mapping"]
            and old["exit"] == 1
            and "positive" not in old
            and old["unknown"] == "exit",
            name,
        )


if __name__ == "__main__":
    exclude()
    cross()
