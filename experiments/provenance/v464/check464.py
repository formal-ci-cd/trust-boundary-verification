"""Check prediction commitments, DAG coverage and matched contrasts without a solver."""

import json
from collections import Counter
from itertools import permutations, product

from forecast464 import register, snapshot
from inputs464 import D, JOBS, PILOT, TOPOLOGY, inputs, key, settings, sha

PIN = "2ec10f94ba2bd11744a40e6950ed0bd9ffe59084cf83c963e169792cfc99055c"


def need(ok, context):
    if not ok:
        raise ValueError(context)


def coverage():
    arcs = tuple(permutations(JOBS, 2))
    acyclic = set()
    for bits in product(range(2), repeat=len(arcs)):
        edges = frozenset(e for e, b in zip(arcs, bits, strict=True) if b)
        if any(all(order.index(x) < order.index(y) for x, y in edges)
               for order in permutations(JOBS)):
            acyclic.add(edges)
    chosen = [frozenset((x, y) for y, p in needs.items() for x in p)
              for needs, always, _ in TOPOLOGY.values() if always is None]
    need(len(chosen) == len(acyclic) == 25 and acyclic == set(chosen), "DAGs")
    need(len(TOPOLOGY) == 43 and set(Counter(k.split("-")[0] for k in PILOT).values()) == {2},
         "orders")


def legacy(bits):
    # Project a family of exact sets to the older existential subset questions.
    answers = list(bits[:3])
    for i in range(3, 57, 18):
        for phase, j in enumerate((i, i + 8)):
            masks = {m for m, b in enumerate(bits[j:j + 8]) if b == "1"}
            need(0 not in masks, "unexpected stuck entry")
            initial = bits[i + 16 + phase] == "1"
            g = any(m & 1 for m in masks)
            p = any(m & 2 for m in masks)
            branch = any((m & 3) == 3 for m in masks)
            need(branch <= initial <= (g and p), "common initial")
            answers.extend([bool(masks), g, p, any(m & 4 for m in masks), branch,
                            any((m & 5) == 5 for m in masks), any((m & 6) == 6 for m in masks),
                            7 in masks, 0 in masks, initial])
        need(bits[i + 16] == bits[i + 17], "a receipt needs both points")
    return tuple(answers)


def check():
    raw = (D / "registered.json").read_bytes()
    rows = snapshot()
    need(sha(raw) == PIN and register(rows) == json.loads(raw), "forecast")
    coverage()
    old = {bits: legacy(bits) for bits in set(rows.values())}
    counts = {label: Counter() for label in ("ancestor", "split")}

    def contrast(label, x, y):
        counts[label]["pairs"] += 1
        counts[label]["aggregate"] += x[:3] != y[:3]
        counts[label]["legacy_with_aggregate"] += old[x] != old[y]
        counts[label]["exact_with_initial_and_aggregate"] += x != y
        counts[label]["additional"] += x != y and old[x] == old[y]

    for a in settings():
        shape, modes, split, delete, fixed, reader, token = a
        val = rows[key(*a)]
        if token == "u":
            s, t = [rows[key(*a[:-1], v)] for v in "01"]
            need(int(val, 2) == int(s, 2) | int(t, 2), ("fork", a))
        if shape.startswith("chain"):
            need(val == rows[key("full" + shape[-3:], *a[1:])], ("closure", a))
        if shape.startswith("middle"):
            strict = rows[key("ancestor" + shape[-3:], *a[1:])]
            explicit = rows[key("wired" + shape[-3:], *a[1:])]
            need(strict == explicit, ("explicit", a))
            if val != strict:
                need(fixed == "0" and modes[JOBS.index(shape[-1])] == "R", ("prerequisite", a))
            contrast("ancestor", val, strict)
        if split == "1":
            atomic = rows[key(shape, modes, "0", delete, fixed, reader, token)]
            contrast("split", atomic, val)
            need(all(x <= y for x, y in zip(atomic[:3], val[:3], strict=True)), ("subset", a))

    # First job fails, middle succeeds; the final replacement runs only in direct mode.
    a = ("middleabc", "NNR", "1", "1", "0", "SFrw", "0")
    b = ("ancestorabc", *a[1:])
    need(rows[key(*a)][39:] == "000001000000010000" and rows[key(*b)][39:] == "0" * 18,
         "last deposit")
    a = ("middleabc", "NRR", "0", "0", "0", "SAwr", "0")
    b = ("ancestorabc", *a[1:])
    left, right = inputs(*a), inputs(*b)
    need(left["source.yml"] == right["source.yml"] and left["reader.yml"] == right["reader.yml"]
         and left["settings.json"].replace(b'"require_successful_ancestors":false',
                                          b'"require_successful_ancestors":true')
         == right["settings.json"], "one setting")
    x, y = rows[key(*a)], rows[key(*b)]
    need(x[:39] == y[:39] and old[x] == old[y] and x[39:] == "000000110000001111"
         and y[39:] == "000000010000000111", "extra observation")
    return counts


if __name__ == "__main__":
    print(json.dumps(check(), sort_keys=True, indent=2))
