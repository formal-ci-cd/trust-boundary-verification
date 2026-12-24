"""Order-search oracle. No dependencies on the two-closure implementation."""

import json
import random
from collections import Counter
from functools import cache
from hashlib import sha256
from itertools import combinations, product


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def encode(obj):
    return (json.dumps(obj, separators=(",", ":"), sort_keys=True) + "\n").encode()


def relations(n, edges):
    """Predecessors as bits. Closure is used for sample identity only."""
    direct = [0] * n
    for i, j in edges:
        direct[j] |= 1 << i
    past = direct.copy()
    for i in range(n):
        for j in range(n):
            if past[j] & (1 << i):
                past[j] |= past[i]
    return tuple(direct), tuple(past)


def partitions(k, labels=()):
    if len(labels) == k:
        yield (-1, *labels)
        return
    for g in range(max(labels, default=-1) + 2):
        yield from partitions(k, labels + (g,))


def small(n):
    pairs = tuple(combinations(range(n), 2))
    for directions in product((-1, 0, 1), repeat=len(pairs)):
        edges = [
            pair[::step] for pair, step in zip(pairs, directions, strict=True) if step
        ]
        direct, past = relations(n, edges)
        if direct == past and all(not row & (1 << i) for i, row in enumerate(past)):
            for labels in partitions(n - 1):
                yield labels, 0, direct, past


def sample(rng, n, i):
    jobs = list(range(n))
    rng.shuffle(jobs)
    publish = jobs[0]
    groups = [-1] * n
    family = (i // 4) % 4
    for j, v in enumerate(jobs[1:]):
        if family == 0:
            groups[v] = 0
        elif family == 1:
            groups[v] = j // 2
        elif family == 2:
            groups[v] = 0 if j < 3 else 1 + (j - 3) // 2
        else:
            groups[v] = rng.randrange(n - 1)
    rename = {}
    labels = tuple(-1 if g < 0 else rename.setdefault(g, len(rename)) for g in groups)
    order = list(range(n))
    rng.shuffle(order)
    edges = [
        pair
        for pair in combinations(order, 2)
        if rng.randrange(8) < (1, 2, 4, 6)[i % 4]
    ]
    return labels, publish, *relations(n, edges)


def panel():
    for n in range(1, 5):
        yield from small(n)
    rng = random.Random(369)
    for n in range(5, 11):
        seen = set()
        while len(seen) < 64:
            labels, publish, direct, past = sample(rng, n, len(seen))
            tag = labels, publish, past
            if tag not in seen:
                seen.add(tag)
                yield labels, publish, direct, past


def strict_masks(n, p):
    return [mask for mask in range(1 << n) if not mask & (1 << p)]


@cache
def failures(n, p):
    # Bit k represents the kth tolerance assignment. A losing child i fails those
    # assignments which mark it strict. All other parts of a state are independent.
    masks = strict_masks(n, p)
    return [
        (1 << len(masks)) - 1,
        [sum(1 << k for k, m in enumerate(masks) if m & (1 << i)) for i in range(n)],
    ]


def explore(labels, p, direct):
    n = len(labels)
    full = (1 << n) - 1
    same = [sum(1 << j for j, g in enumerate(labels) if g == label) for label in labels]
    universe, strict = failures(n, p)
    observations = [0, 0, 0]
    entries = set()

    @cache
    def visit(done, winners):
        if done == full:
            failed = 0
            for i in range(n):
                if not winners & (1 << i):
                    failed |= strict[i]
            return universe ^ failed, failed
        yes = no = 0
        for i, required in enumerate(direct):
            bit = 1 << i
            if bit & done or required & ~done:
                continue
            new = done | bit, winners if winners & same[i] else winners | bit
            successes, failures_after = visit(*new)
            if i == p:
                entries.add(new)
                observations[0] |= successes & ~failures_after
                observations[1] |= failures_after & ~successes
                observations[2] |= successes & failures_after
            yes |= successes
            no |= failures_after
        check((yes | no) == universe, "incomplete state")
        return yes, no

    possible = visit(0, 0)
    a, b, c = observations
    check(
        entries and (a | c, b | c) == possible and (a | b | c) == universe,
        "entry coverage",
    )
    values = bytes(
        sum(1 << i for i, bits in enumerate(observations) if bits & (1 << k))
        for k in range(universe.bit_length())
    )
    return values, visit.cache_info().currsize, len(entries)


def examples():
    # The same two schedules. Only the hidden choice in the state at P differs.
    traces = ["Puv", "Pvu"]

    def classify(groups):
        mask = 0
        for outcomes in groups:
            mask |= 4 if len(outcomes) == 2 else 1 if True in outcomes else 2
        return mask

    pair = explore((-1, 0, 0), 0, (0, 1, 1))[0][1]  # only u is strict
    ends = [s.index("u") < s.index("v") for s in traces]
    after = classify([set(ends)])
    frozen = classify([{outcome} for outcome in ends])
    single = explore((-1, 0), 0, (0, 1))[0][1]
    nondeterministic = classify(
        [{False, True}]
    )  # choose u success or I/O failure after P
    check(
        (pair, after, frozen, single, nondeterministic) == (4, 4, 3, 1, 4),
        "boundary cases",
    )
    return {
        "traces": traces,
        "late": after,
        "frozen": frozen,
        "ordinary": single,
        "independent_failure": nondeterministic,
    }


def summarize(challenge=None):
    fingerprint = sha256()
    values = sha256()
    groups = {n: Counter() for n in range(1, 11)}
    classes = Counter()
    for labels, p, direct, past in panel():
        n = len(labels)
        tag = encode([labels, p, direct, past])
        fingerprint.update(tag)
        row, states, observed = explore(labels, p, direct)
        if challenge:
            challenge(labels, p, direct, past, row)
        values.update(tag + row)
        stats = groups[n]
        stats.update(graphs=1, assignments=len(row), states=states, entries=observed)
        sizes = Counter(labels).values()
        stats["largest_group"] = max(stats["largest_group"], max(sizes))
        stats["most_collisions"] = max(
            stats["most_collisions"], sum(k > 1 for k in sizes)
        )
        classes.update(row)
    check(
        [g["assignments"] for g in groups.values()]
        == [1, 6, 152, 8760, 1024, 2048, 4096, 8192, 16384, 32768],
        "input totals",
    )
    check(
        set(classes) == set(range(1, 8)) and sum(classes.values()) == 73431, "answers"
    )
    return {
        "panel_sha256": fingerprint.hexdigest(),
        "rows_sha256": values.hexdigest(),
        "sizes": groups,
        "masks": classes,
        "controls": examples(),
    }


if __name__ == "__main__":
    print(json.dumps(summarize(), sort_keys=True, indent=2))
