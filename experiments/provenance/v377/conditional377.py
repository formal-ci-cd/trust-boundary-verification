"""Predictions from precedence edges only. No execution orders or state enumeration."""

import json
import sys
from collections import Counter
from hashlib import sha256
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v365"))
from cut365 import strict_orders, unpack
from obligations365 import closure

P = 4
V = tuple(range(5))
RULES = tuple(aux * 4 + condition for aux in "AD" for condition in "ADF")


def need(ok, label):
    if not ok:
        raise ValueError(label)


def representatives():
    # Swap names and their two participants. These are relabellings, not schedules.
    family = [
        tuple((2 * ((i // 2) ^ switch) + ((i % 2) ^ flips[i // 2])) for i in range(4))
        + (P,)
        for switch in (0, 1)
        for flips in product((0, 1), repeat=2)
    ]
    need(len(set(family)) == 8, "group")
    seen = set()
    for rel in sorted(strict_orders()):
        edges = as_edges(rel)
        images = {p: sum(1 << (5 * p[i] + p[j]) for i, j in edges) for p in family}
        for t in range(16):
            if (rel, t) in seen:
                continue
            orbit = {
                (images[p], sum(1 << p[i] for i in range(4) if t >> i & 1))
                for p in family
            }
            need(min(orbit) == (rel, t) and seen.isdisjoint(orbit), "partition")
            seen.update(orbit)
            yield rel, t
    need(len(seen) == 67696, "all inputs")


def as_edges(rel):
    return {(i, j) for i, row in enumerate(unpack(rel)) for j in V if row >> j & 1}


def cyclic(graph):
    return any((i, i) in graph for i in V)


def bits(t, h, e):
    if cyclic(t):
        return 0
    if cyclic(h):
        return 2
    remaining = e - t
    one = all((P, u) not in h for u, _ in remaining)
    two = any((P, v) not in t for _, v in remaining)
    four = any((u, P) not in h for u, _ in remaining)
    return int(one) + 2 * two + 4 * four


def answers(g, tolerance):
    need(
        not cyclic(g) and g == closure(V, g) and 0 <= tolerance < 16,
        "strict partial order",
    )
    pred = {i: {j for j in V if (j, i) in g} for i in V}
    b = pred[P]
    direct = {u for u in b if not any((u, v) in g for v in b)}
    r = {i for i in range(4) if (P, i) not in g}
    e = {(i, i ^ 1) for i in range(4) if not (tolerance >> i) & 1}

    def require_protected(vertices):
        return {(u, v) for u, v in e if u in vertices}

    eb = require_protected(b)
    ei = require_protected(direct)
    h = closure(V, g | e)
    tb = closure(V, g | eb)
    ti = closure(V, g | ei)
    q = any(
        not cyclic(closure(V, g | {(v, u)} | require_protected(pred[u] | pred[v])))
        for u, v in eb - g
    )
    any_failure = bool(e - g)
    prior_failure = any(u in r and v in r for u, v in e - g)

    def row(mask, missing, failed=any_failure):
        return mask, int(failed), int(missing), int(bool(mask & 5)), int(bool(mask & 6))

    baseline = bits(g, h, e)
    return {
        "AAAAA": row(baseline, False),
        "AAAAD": row(bits(ti, h, e), bool(ei - g)),
        "AAAAF": row(2 if eb - g else 0, not cyclic(tb)),
        "DDDDA": row(baseline, False),
        "DDDDD": row(bits(tb, h, e), q),
        "DDDDF": row(2 if q else 0, not cyclic(tb), prior_failure),
    }


def predictions():
    for c, t in representatives():
        values = answers(as_edges(c), t)
        for rule in RULES:
            yield f"{c:07x}-{t:x}-{rule}", values[rule]


def record(k, values):
    return (" ".join(map(str, (k, *values))) + "\n").encode("ascii")


def summary(verbose):
    sha = sha256()
    tab = {rule: Counter() for rule in RULES}
    bit_counts = {rule: Counter() for rule in RULES}
    examples = {}
    for key, value in predictions():
        rule = key.split("-")[-1]
        mask, failed, missing, success_receipt, failure_receipt = value
        line = record(key, value)
        sha.update(line)
        if verbose:
            sys.stdout.buffer.write(line)
        c = tab[rule]
        c["count"] += 1
        c["sent_failure"] += failed
        c["no_receipt"] += missing
        c["success_receipt"] += success_receipt
        c["failure_receipt"] += failure_receipt
        c["saved"] += bool(mask)
        c["branches"] += bool(mask & 4)
        c["separate"] += bool(mask and failed)
        c["extra"] += bool(mask and failed and not failure_receipt)
        bit_counts[rule][mask] += 1
        if mask and failed and not failure_receipt:
            examples.setdefault(rule, key)
        need((mask or missing) and not (failure_receipt and not failed), key)
    need(all(x["count"] == 8960 for x in tab.values()), "representatives")
    return {
        "sha256": sha.hexdigest(),
        "total_rows": sum(r["count"] for r in tab.values()),
        "columns": [
            "key",
            "mask",
            "sent_failure",
            "no_receipt",
            "success_receipt",
            "failure_receipt",
        ],
        "summary": tab,
        "masks": bit_counts,
        "first_separation": examples,
    }


if __name__ == "__main__":
    emit = sys.argv[1:] == ["--rows"]
    result = summary(emit)
    if not emit:
        print(json.dumps(result, indent=2, sort_keys=True))
