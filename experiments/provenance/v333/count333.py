"""Auxiliary PC projections on a finite DAG, unrelated to the solver's internal encoding."""

import json
from collections import Counter
from functools import cache
from itertools import combinations, product


def need(test, name):
    if not test:
        raise ValueError(name)


def pc_count(n, edges):
    """Sum 3**len(A) for all antichains using a fixed transitive closure."""
    need(n >= 0, "negative size")
    below = [0] * n
    for u, v in edges:
        need(0 <= u < n and 0 <= v < n, "vertex")
        below[v] |= 1 << u
    for k in range(n):
        for v in range(n):
            if below[v] & (1 << k):
                below[v] |= below[k]
    neighbors = below.copy()
    for u in range(n):
        need(not below[u] & (1 << u), "cycle")
        for v in range(n):
            if below[v] & (1 << u):
                neighbors[u] |= 1 << v

    @cache
    def total(s):
        if not s:
            return 1
        bit = s & -s
        other = s ^ bit
        return total(other) + 3 * total(other & ~neighbors[bit.bit_length() - 1])

    result = total((1 << n) - 1)
    total.cache_clear()
    return result


def explicit(n, edges):
    """Step one job without taking the transitive closure or counting antichains."""
    parents = [[u for u, v in edges if v == k] for k in range(n)]
    work = [(0,) * n]
    seen = set(work)
    while work:
        pc = work.pop()
        for j, x in enumerate(pc):
            if x == 3 or (x == 0 and any(pc[u] != 3 for u in parents[j])):
                continue
            new = pc[:j] + (x + 1,) + pc[j + 1 :]
            if new not in seen:
                seen.add(new)
                work.append(new)
    return seen


def small(n):
    candidates = list(combinations(range(n), 2))
    counts = Counter()
    for enabled in product((False, True), repeat=len(candidates)):
        edges = [e for e, flag in zip(candidates, enabled, strict=True) if flag]
        actual = explicit(n, edges)
        direct = {
            x
            for x in product(range(4), repeat=n)
            if all(not x[v] or x[u] == 3 for u, v in edges)
        }
        need(actual == direct, "admissible configurations")
        size = pc_count(n, edges)
        need(
            size
            == len(actual)
            == pc_count(n, [(n - 1 - u, n - 1 - v) for u, v in edges]),
            "counts and reverse numbering",
        )
        counts[size] += 1
    need(
        sum(counts.values()) == 1 << len(candidates)
        and min(counts) == 1 + 3 * n
        and max(counts) == 4**n,
        "bounds",
    )
    return {
        "graphs": sum(counts.values()),
        "min": min(counts),
        "max": max(counts),
        "reachable_vectors_summed": sum(n * c for n, c in counts.items()),
    }


def robdd(pairs, grouped):
    """Exact nonterminal nodes of the projected membership function for disjoint chains."""
    order = list(range(4 * pairs))
    if not grouped:
        order.sort(key=lambda i: (i % 4 >= 2, i))
    unique = {}
    accepted = 0

    def build(index, bits):
        nonlocal accepted
        if index == len(order):
            ok = all(
                (bits >> (4 * j)) & 3 == 3 or (bits >> (4 * j + 2)) & 3 == 0
                for j in range(pairs)
            )
            accepted += ok
            return int(ok)
        zero = build(index + 1, bits)
        one = build(index + 1, bits | (1 << order[index]))
        if zero == one:
            return zero
        return unique.setdefault((index, zero, one), len(unique) + 2)

    build(0, 0)
    need(accepted == 7**pairs, "satisfying assignments")
    return len(unique)


def main():
    for n, edges in [(1, [(0, 0)]), (2, [(0, 1), (1, 0)]), (2, [(0, 2)])]:
        try:
            pc_count(n, edges)
        except ValueError:
            continue
        raise ValueError("invalid input accepted")
    large = []
    for n in (10, 22, 31, 40, 48):
        h = n - 1
        independent = pc_count(h, [])
        chain = pc_count(h, [(j, j + 1) for j in range(h - 1)])
        need((independent, chain) == (4**h, 1 + 3 * h), n)
        large.append(
            {
                "source_jobs": n,
                "helpers": h,
                "wide_exact": str(independent),
                "chain": chain,
            }
        )
    bdds = []
    for r in range(1, 5):
        grouped, separated = robdd(r, True), robdd(r, False)
        need(grouped == 4 * r and separated == 4 * (2**r - 1), "BDD size")
        bdds.append(
            {"pairs": r, "vectors": 7**r, "grouped": grouped, "separated": separated}
        )
    return {
        "v316": large,
        "topologically_numbered": [small(n) for n in range(6)],
        "toy_robdd": bdds,
    }


if __name__ == "__main__":
    result = main()
    print(json.dumps(result, indent=2, sort_keys=True))
