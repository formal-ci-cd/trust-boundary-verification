"""Frozen serial-write inputs, independent enumeration of visible continuations."""

import sys
from collections import defaultdict
from itertools import product
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v191"))
from series import frozen, material, plan, require, sha

ORIGINAL = "870554a93f7950446886cc5fcd82c716650eaa6e5d497163dec692a2d95645b7"


def predict(seq, gate, write):
    n = len(seq) + 1
    states = [defaultdict(set) for _ in range(n)]
    completions = [set() for _ in range(n)]
    for topic in (False, True):
        for schedule in product((False, True), repeat=n - 1):
            incumbent = 0
            ok = True
            path = [topic]
            snapshots = {0: tuple(path)}
            for i, (kind, deletes) in enumerate(zip(seq, schedule, strict=True), 1):
                enabled = kind == "A" or (ok and kind != "S" and (kind != "T" or topic))
                if not enabled:
                    path.append("skip")
                elif kind != "C" and deletes:
                    incumbent = i
                    path.append("new")
                    snapshots[i] = tuple(path)
                else:
                    path.append("preserve")
                    if kind not in ("T", "K"):
                        ok = False
            accepts = gate == "all" or (gate == "success") == ok
            completions[incumbent].add(accepts)
            for i, s in snapshots.items():
                states[i][s].add(i == incumbent and accepts)
    out = []
    for i, record in enumerate(states):
        possible = set().union(*record.values())
        final = completions[i]
        yes = True in possible
        no = False in possible
        initial = any(
            len(
                set().union(
                    *(vals for prefix, vals in record.items() if prefix[0] == head)
                )
            )
            == 2
            for head in (False, True)
        )
        same = any(len(k) == 2 for k in record.values())
        out.append(
            [
                bool(record),
                yes,
                yes and write,
                bool(record),
                yes,
                no,
                same,
                False,
                bool(final),
                True in final,
                False in final,
                False,
                False,
                initial,
            ]
        )
        require(same <= initial <= (yes and no), "quantifiers")
    return out


def design():
    prev = plan()
    require(sha(frozen(prev)) == ORIGINAL, "old registry")
    out = {}
    for key, r in prev.items():
        p = predict(*r["args"])
        for i, row in enumerate(p):
            require(
                row[:3]
                == [r["expected"][x + str(i)] for x in ("save", "get", "write")],
                key,
            )
        out[key] = {"hashes": r["files"], "expected": p}
    require(
        len(out) == 1512 and sum(len(r["expected"]) for r in out.values()) == 5832,
        "cases",
    )
    return out


def inputs(key, record):
    seq, gate, w = key.split("-")
    y = material(seq, gate, w == "1")
    require({name: sha(v) for name, v in y.items()} == record["hashes"], key)
    return y


if __name__ == "__main__":
    d = design()
    rows = [x for r in d.values() for x in r["expected"]]
    print(
        sha(frozen(d)),
        len(rows),
        [sum(c) for c in zip(*rows, strict=True)],
        sum(x[4] and x[5] for x in rows),
    )
