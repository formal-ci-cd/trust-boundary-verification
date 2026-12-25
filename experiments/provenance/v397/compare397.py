"""Generate one-cover additions, jointly relabelled pairs and blind finite predictions."""

import json
from collections import Counter
from functools import cache
from hashlib import sha256
from itertools import combinations, permutations

P = 4
MODES = ("AAAAA", "DDDDD")
GROUP = tuple(p + (P,) for p in permutations(range(P)) if p[0] // 2 == p[1] // 2)
HELPER_MASK = sum(1 << (5 * i + j) for i in range(P) for j in range(P))


def need(ok, why):
    if not ok:
        raise ValueError(why)


def bit(i, j):
    return 1 << (5 * i + j)


def predecessors(c, j):
    return {i for i in range(P) if c & bit(i, j)}


def covers(c, j):
    prior = predecessors(c, j)
    return {i for i in prior if not any(c & bit(i, k) for k in prior)}


@cache
def structures():
    # Distinct subsets of the 12 possible helper arcs. Keep strict transitive relations.
    rel = [0]
    for i in range(P):
        for j in range(P):
            if i != j:
                rel += [r | bit(i, j) for r in rel]
    posets = [
        r
        for r in rel
        if all(
            not (r & bit(i, j) and r & bit(j, k)) or r & bit(i, k)
            for i in range(P)
            for j in range(P)
            for k in range(P)
        )
    ]
    need(len(posets) == 219, "labelled helper orders")
    rows = []
    for g in posets:
        for size in range(1, P + 1):
            for target in combinations(range(P), size):
                if any(g & bit(i, j) for i in target for j in target):
                    continue

                def extend(chosen, g=g):
                    prior = set(chosen)
                    for j in chosen:
                        prior.update(predecessors(g, j))
                    return g | sum(bit(i, P) for i in prior)

                right = extend(target)
                for x in target:
                    left = extend(set(target) - {x})
                    need(
                        covers(left, P) | {x} == covers(right, P) == set(target)
                        and x not in covers(left, P),
                        "cover addition",
                    )
                    rows.append((left, right, x))
    need(len({(a, b) for a, b, _ in rows}) == len(rows), "redundant edge")
    return tuple(sorted(rows))


def tag(c, t, m):
    return f"{c:07x}-{t:x}-{m}"


def parse(key):
    c, t, m = key.split("-")
    c, t = int(c, 16), int(t, 16)
    need(m in MODES and 0 <= t < 16 and 0 <= c < 1 << 20 and key == tag(c, t, m), key)
    return c, t, m


@cache
def transform(c, p):
    return sum(bit(p[i], p[j]) for i in range(P) for j in range(P + 1) if c & bit(i, j))


@cache
def tolerance(t, p):
    return sum(1 << p[i] for i in range(P) if t & (1 << i))


def orbit(c, d, t):
    return {(transform(c, p), tolerance(t, p), transform(d, p)) for p in GROUP}


@cache
def catalogue():
    counts = Counter()
    for c, d, _ in structures():
        for t in range(16):
            counts[min(orbit(c, d, t))] += 1
    for (c, t, d), n in counts.items():
        need(len(orbit(c, d, t)) == n, "orbit size")
    return counts


@cache
def pairs(mode=None, quotient=True):
    """Ordered tuple of (left_key,right_key); apply the SAME permutation on both sides."""
    need(mode is None or mode in MODES, "condition")
    rules = MODES if mode is None else (mode,)
    keys = (
        catalogue().keys()
        if quotient
        else ((c, t, d) for c, d, _ in structures() for t in range(16))
    )
    return tuple(
        sorted((tag(c, t, m), tag(d, t, m)) for c, t, d in keys for m in rules)
    )


@cache
def orders(g):
    return tuple(
        order
        for order in permutations(range(P))
        if all(
            not g & bit(i, j) or order.index(i) < order.index(j)
            for i in range(P)
            for j in range(P)
        )
    )


@cache
def helper_paths(g, t, mode):
    paths = []
    deps = [covers(g, i) for i in range(P)]
    for order in orders(g):
        jobs, raw = ["?"] * P, ["?"] * P
        prefixes = [("????", "????")]
        for i in order:
            if mode == "DDDDD" and any(jobs[j] != "S" for j in deps[i]):
                jobs[i] = raw[i] = "K"
            elif raw[i ^ 1] == "S":
                raw[i] = "F"
                jobs[i] = "S" if t & (1 << i) else "F"
            else:
                jobs[i] = raw[i] = "S"
            prefixes.append(("".join(jobs), "".join(raw)))
        paths.append(tuple(prefixes))
    return paths


@cache
def evaluate(key):
    """Terminal (7 job results,5 raw uploads,destination) and entry alternatives."""
    c, t, m = parse(key)
    parents = covers(c, P)
    finals = set()
    by_state = {}
    for prefixes in helper_paths(c & HELPER_MASK, t, m):
        jobs, raw = prefixes[-1]
        runs = m == "AAAAA" or all(jobs[j] == "S" for j in parents)
        receiver = "W" if "F" in jobs else "R"
        result = "S" if runs else "K"
        download = "S" if runs else "F"
        readers = download + "K" if receiver == "R" else "K" + download
        finals.add((jobs + result + readers, raw + result, receiver if runs else "-"))
        if runs:
            for state in prefixes:
                if all(state[0][j] != "?" for j in parents):
                    by_state[state] = by_state.get(state, 0) | (
                        2 if receiver == "W" else 1
                    )
    need(finals, key)
    mask = 0
    for paths in by_state.values():
        mask |= 4 if paths == 3 else paths
    return frozenset(finals), mask


def prediction(left, right):
    a, x = evaluate(left)
    b, y = evaluate(right)
    return a == b, bool(x & 4), bool(y & 4)


def targets(mode=None):
    """Quotient pairs where the terminal projection is equal and the branch disappears."""
    return tuple(
        (x, y) for x, y in pairs(mode) if prediction(x, y) == (True, True, False)
    )


def line(x, y):
    same, before, after = prediction(x, y)
    return f"{x} {y} {int(same)} {int(before)} {int(after)}\n".encode("ascii")


def features(x, y):
    a, m = evaluate(x)
    _, n = evaluate(y)
    same, p, q = prediction(x, y)
    loss = p and not q
    c, t, mode = parse(x)
    d, t2, mode2 = parse(y)
    extra = covers(d, P) - covers(c, P)
    need(
        len(extra) == 1
        and t == t2
        and mode == mode2
        and c & HELPER_MASK == d & HELPER_MASK,
        "pair",
    )
    j = next(iter(extra))
    # A direct cause for a changed terminal projection must be a suppressed publication.
    suppressed = mode == "DDDDD" and any(
        jobs[P] == "S" and jobs[j] != "S" for jobs, _, _ in a
    )
    need(same == (not suppressed) and not (q and not p), ("invariant", x, y))
    return {
        "pairs": 1,
        "equal": same,
        "changed": not same,
        "branch_before": p,
        "branch_after": q,
        "lost": loss,
        "gained": q and not p,
        "equal_and_lost": same and loss,
        "equal_and_branch_before": same and p,
        "equal_and_never_published": same and not m,
        "equal_and_both_destinations": same and bool(m & 5) and bool(m & 6),
        "equal_and_mask_changed": same and m != n,
        "equal_and_one_destination": same and bool(m) and not (m & 5 and m & 6),
        "equal_and_all_terminal_uploads_fixed": same and len(a) == 1,
        "changed_and_lost": not same and loss,
    }


def summary():
    out = {"structural_pairs": len(structures()), "modes": {}}
    for m in MODES:
        size = Counter()
        weighted = Counter()
        unweighted = Counter()
        labels = Counter()
        for x, y in pairs(m):
            c, t, _ = parse(x)
            d, _, _ = parse(y)
            n = catalogue()[c, t, d]
            size[n] += 1
            vals = features(x, y)
            unweighted.update(vals)
            weighted.update({k: v * n for k, v in vals.items()})
        for x, y in pairs(m, False):
            labels.update(features(x, y))
        need(labels == weighted, m)
        out["modes"][m] = {
            "quotient": dict(unweighted),
            "labelled": dict(labels),
            "orbits": dict(size),
        }
    for kind, items in (
        ("combined", pairs()),
        ("all_labelled", pairs(None, False)),
        ("targets", targets()),
    ):
        h = sha256()
        for x, y in items:
            h.update(line(x, y))
        out[kind] = {
            "pairs": len(items),
            "sha256": h.hexdigest(),
            "different_keys": len({k for xy in items for k in xy}),
        }
    return out


if __name__ == "__main__":
    print(json.dumps(summary(), indent=2, sort_keys=True))
