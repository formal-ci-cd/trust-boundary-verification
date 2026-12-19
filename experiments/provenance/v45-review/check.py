"""Independent one-step test of per-edge dependency grouping. Standard library only."""

import json
from functools import cache, reduce
from itertools import combinations, product
from operator import or_

# Bits ordered as (shared, untrusted via shared, selected origin).
S, U, T = 4, 2, 1


def require(condition, details):
    if not condition:
        raise ValueError(details)


def masks(n):
    return range(1 << n)


def old_result(inputs, edges, may, trace):
    shared = taint = origin = False
    for bit, (present, read, h, u, tag) in enumerate(inputs):
        if may and present and read and edges & (1 << bit):
            shared |= h
            taint |= h and u
            origin |= trace and tag
    return S * shared + U * taint + T * origin


def classify(row, may, trace):
    present, read, h, u, tag = row
    if not (may and present and read):
        return 0
    code = (S + U * u) if h else 0
    return code | (tag if trace else 0)


def apply(bits, rows):
    return reduce(or_, (v for i, v in enumerate(rows) if bits >> i & 1), 0)


@cache
def compare(rows, classes):
    # Include all class bits even when the class has no member.
    current = tuple(v if v in rows else 0 for v in classes)
    old = tuple(apply(e, rows) for e in masks(len(rows)))
    new = tuple(apply(g, current) for g in masks(len(classes)))
    for e, value in enumerate(old):
        g = sum(
            1 << j
            for j, v in enumerate(classes)
            if any(x == v and (e >> i & 1) for i, x in enumerate(rows))
        )
        require(new[g] == value, ("compress", rows, e, g))
    for g, value in enumerate(new):
        e = sum(
            1 << i
            for i, x in enumerate(rows)
            if x and (g >> classes.index(x) & 1)
        )
        require(old[e] == value, ("lift", rows, g, e))
    # Independent choices for each output. Compare whole pairs, not just marginals.
    a = frozenset(product(old, repeat=2))
    b = frozenset(product(new, repeat=2))
    require(a == b, ("pair", rows))
    return a, b


def write_result(old, result, op, execute, influence):
    if not execute or op == 0:
        return old
    if op == 1:
        return 0
    return result | (U if influence else 0)


def raw_cases(trace, classes):
    rows_checked = old_checked = write_cases = 0
    for x, y, may in product(product((0, 1), repeat=5), product((0, 1), repeat=5), (0, 1)):
        raw = (x, y)
        rows = tuple(classify(q, may, trace) for q in raw)
        rows_checked += 1
        for e in masks(2):
            require(old_result(raw, e, may, trace) == apply(e, rows), ("gate", raw, e))
            old_checked += 1
        before, after = compare(rows, classes)
        state = tuple(S * h + U * u + T * trace * tag for _, _, h, u, tag in raw)
        for ops, execute, influence in product(product(range(3), repeat=2), (0, 1), (0, 1)):
            def next_states(results):
                return {
                    (
                        write_result(state[0], a, ops[0], execute, influence),
                        write_result(state[1], b, ops[1], execute, influence),
                    )
                    for a, b in results
                }

            require(next_states(before) == next_states(after), ("write", raw, ops))
            write_cases += 1
    return {"raw_inputs": rows_checked, "edge_values": old_checked, "write_cases": write_cases}


def check(trace):
    classes = (1, 4, 5, 6, 7) if trace else (4, 6)
    result = raw_cases(trace, classes)
    # Every possible support, with and without neutral rows and duplicates.
    count = 0
    for size in range(len(classes) + 1):
        for support in combinations(classes, size):
            for rows in (support, (0, *support, *support)):
                compare(rows, classes)
                count += 1
    return {**result, "support_cases": count, "classes": [f"{x:03b}" for x in classes]}


def mutations():
    failures = {}

    def difference(name, reference, mutant):
        require(reference != mutant, name)
        failures[name] = {
            "lost": sorted(reference - mutant),
            "added": sorted(mutant - reference),
        }

    def choices(*rows):
        return {apply(bits, rows) for bits in masks(len(rows))}

    # Projecting class identity onto fewer coordinates loses valid combinations.
    difference("merge_origin", choices(4, 5), choices(4 | 5))
    difference("merge_trust", choices(4, 6), choices(4 | 6))
    difference("assume_tag_implies_shared", choices(1), choices(0))
    difference("uncoupled_channels", choices(7), choices(4, 2, 1))
    allowed = choices(7)
    difference(
        "tie_outputs_or_freeze_across_steps",
        set(product(allowed, repeat=2)),
        {(v, v) for v in allowed},
    )
    # Multiplicity and individual edge labels are outside the preserved observations.
    difference(
        "observe_individual_edges",
        set(product((0, 1), repeat=2)),
        {(0, 0), (1, 1)},
    )
    return failures


if __name__ == "__main__":
    data = {"plain": check(False), "traced": check(True), "mutations": mutations()}
    print(json.dumps(data, indent=2, sort_keys=True))
