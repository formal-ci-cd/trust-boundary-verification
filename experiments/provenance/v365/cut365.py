"""Static reachability sets for two races separated by an arbitrary publication cut."""

import json
import sys
from collections import Counter
from functools import cache
from hashlib import sha256
from itertools import combinations, product

N = 5
PUBLISH = 4
NAMES = ((0, 1), (2, 3))
WINNERS = tuple(sum(1 << j for j in pair) for pair in product(*NAMES))
ENDPOINTS = (1 << PUBLISH) - 1


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def edge(i, j):
    return 1 << (N * i + j)


def pack(rows):
    return sum(row << (N * i) for i, row in enumerate(rows))


def unpack(rel):
    return tuple((rel >> (N * i)) & ((1 << N) - 1) for i in range(N))


def strict_orders():
    # Each unordered pair of vertices is either comparable one way, or incomparable.
    states = [(0, edge(i, j), edge(j, i)) for i, j in combinations(range(N), 2)]
    for choices in product(*states):
        rel = sum(choices)
        rows = unpack(rel)
        if all(
            not a & (1 << j) or not b & ~a for a in rows for j, b in enumerate(rows)
        ):
            yield rel


def extend(orders, n):
    # Add vertex n with a lower set L and upper set U, preserving the old order.
    for rows in orders:
        lower = [
            l
            for l in range(1 << n)
            if all(not row & l or l & (1 << i) for i, row in enumerate(rows))
        ]
        upper = [
            u
            for u in range(1 << n)
            if all(not u & (1 << i) or not row & ~u for i, row in enumerate(rows))
        ]
        for l, u in product(lower, upper):
            if l & u or any(l & (1 << i) and u & ~row for i, row in enumerate(rows)):
                continue
            yield tuple(
                row | ((1 << n) if l & (1 << i) else 0) for i, row in enumerate(rows)
            ) + (u,)


def relations():
    grown = [()]
    for n in range(N):
        grown = list(extend(grown, n))
    ids = sorted(strict_orders())
    check(
        len(set(ids)) == len(ids) == 4231 and ids == sorted(map(pack, grown)),
        "partial orders",
    )
    return ids


def orient(rows, winners):
    # Every winner must precede its partner. Close the graph and reject cycles.
    out = list(rows)
    for pair in NAMES:
        for i in pair:
            if winners & (1 << i):
                out[i] |= 1 << (i ^ 1)
    for k in range(N):
        for i in range(N):
            if out[i] & (1 << k):
                out[i] |= out[k]
    if any(row & (1 << i) for i, row in enumerate(out)):
        return None
    return out


def profiles(rel):
    rows = unpack(rel)
    exact, raw, local = [], [], []
    for winners in WINNERS:
        if any(rows[i ^ 1] & (1 << i) for i in range(PUBLISH) if winners & (1 << i)):
            continue
        local.append(winners)
        closure = orient(rows, winners)
        if closure is None:
            continue
        fixed = (
            sum(1 << i for i in range(PUBLISH) if closure[i] & (1 << PUBLISH)) & winners
        )
        possible = winners & ~closure[PUBLISH]
        # Shortcut: one earlier endpoint binds a race. A winner counts as
        # schedulable early unless the input poset alone forces it to be late.
        first = (
            sum(
                1 << i
                for i in range(PUBLISH)
                if (rows[i] | rows[i ^ 1]) & (1 << PUBLISH)
            )
            & winners
        )
        last = winners & ~rows[PUBLISH]
        check(
            first & fixed == first
            and fixed & possible == fixed
            and possible & last == possible,
            rel,
        )
        exact.append((winners, fixed, possible))
        raw.append((winners, first, last))
    check(exact, rel)
    return tuple(exact), tuple(raw), tuple(local)


def terminal(winners, tolerance):
    return 2 if ENDPOINTS & ~winners & ~tolerance else 1


@cache
def classify(profiles, tolerance):
    # Reachable outcomes for all assignments agreeing on an already fixed winner set.
    def possible(known):
        answers = 0
        for w, _, _ in profiles:
            if w & known == known:
                answers |= terminal(w, tolerance)
        return answers

    bits = 0
    for _, minimum, maximum in profiles:
        broad = possible(minimum)
        narrow = possible(maximum)
        check(narrow & broad == narrow and narrow != 0, "extension")
        if broad == 3:
            bits |= 4
        if narrow != 3:
            bits |= narrow
    return bits


def records():
    for rel in relations():
        exact, raw, local = profiles(rel)
        for t in range(16):
            result = classify(exact, t)
            line = f"{rel} {t} {result}\n".encode("ascii")
            yield line, rel, t, result, classify(raw, t), local, exact


def report():
    sha = sha256()
    masks = Counter()
    ablations = {}
    for name in ("ignore_joint_feasibility", "base_order_cut"):
        ablations[name] = {
            "count": 0,
            "orders": set(),
            "changes": Counter(),
            "example": None,
        }
    for line, rel, t, result, raw, local, exact in records():
        sha.update(line)
        masks[result] += 1
        winners = [w for w, _, _ in exact]
        outcomes = 0
        for w in winners:
            outcomes |= terminal(w, t)
        implied = 3 if result & 4 else result
        check(outcomes == implied, (rel, t))
        local_outcomes = 0
        for w in local:
            local_outcomes |= terminal(w, t)
        for name, old, new in (
            ("ignore_joint_feasibility", local_outcomes, outcomes),
            ("base_order_cut", raw, result),
        ):
            if old == new:
                continue
            row = ablations[name]
            row["count"] += 1
            row["orders"].add(rel)
            row["changes"][f"{old}->{new}"] += 1
            if row["example"] is None:
                row["example"] = {
                    "relation": rel,
                    "tolerance": t,
                    "approximate": old,
                    "exact": new,
                    "edges": [
                        [i, j]
                        for i, j in product(range(N), repeat=2)
                        if rel & edge(i, j)
                    ],
                    "locally_allowed_winner_masks": local,
                    "joint_winners_min_max_masks": exact,
                }
    for row in ablations.values():
        row["orders"] = len(row["orders"])
    check(sum(masks.values()) == 67696 and set(masks) <= set(range(1, 8)), "coverage")
    return {
        "rows": sum(masks.values()),
        "orders": 4231,
        "sha256": sha.hexdigest(),
        "masks": masks,
        "ablations": ablations,
    }


if __name__ == "__main__":
    if sys.argv[1:] == ["--rows"]:
        for line, *_ in records():
            sys.stdout.buffer.write(line)
    else:
        print(json.dumps(report(), indent=2, sort_keys=True))
