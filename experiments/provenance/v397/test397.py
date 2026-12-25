"""Independent controls for the one-edge comparison. No measured answers required."""

import unittest
from collections import defaultdict
from functools import cache
from itertools import combinations, permutations

from compare397 import (
    evaluate,
    pairs,
    parse,
    prediction,
    structures,
    targets,
)
from reconcile397 import distinguished, single


def graph(c):
    return {(i, j) for i in range(5) for j in range(5) if c >> (5 * i + j) & 1}


def encode(arcs):
    return sum(2 ** (5 * i + j) for i, j in arcs)


def close(arcs):
    relation = set(arcs)
    for k in range(5):
        relation |= {
            (i, j)
            for i in range(5)
            for j in range(5)
            if (i, k) in relation and (k, j) in relation
        }
    return relation


def reduced(relation):
    return {
        (i, j)
        for i, j in relation
        if not any((i, k) in relation and (k, j) in relation for k in range(5))
    }


@cache
def schedules(c):
    arcs = graph(c)
    return tuple(
        order
        for order in permutations(range(5))
        if all(order.index(i) < order.index(j) for i, j in arcs)
    )


def simulate(key):
    # Independent 5-job replay. For D on every job, a failed or skipped ancestor
    # forces a non-success on some direct parent. Check all ancestors here.
    c, t, m = parse(key)
    arcs = graph(c)
    alternatives = defaultdict(set)
    raw_finals = set()
    for order in schedules(c):
        pool = set()
        raw = ["?"] * 5
        jobs = ["?"] * 5
        entry = None
        for j in order:
            if m == "DDDDD" and any(b == j and jobs[a] != "S" for a, b in arcs):
                raw[j] = jobs[j] = "K"
            elif j // 2 in pool:
                raw[j] = "F"
                jobs[j] = "S" if (t >> j) & 1 else "F"
            else:
                pool.add(j // 2)
                jobs[j] = raw[j] = "S"
                if j == 4:
                    entry = (tuple(jobs), tuple(raw), frozenset(pool))
        if entry is None:
            target = "-"
            receiver = "KF"
        elif "F" in jobs:
            target = "W"
            receiver = "KS"
        else:
            target = "R"
            receiver = "SK"
        if entry:
            alternatives[entry].add(target)
        raw_finals.add(("".join(jobs) + receiver, "".join(raw), target))
    mask = 0
    for possible in alternatives.values():
        mask |= 4 if len(possible) == 2 else (1 if "R" in possible else 2)
    return raw_finals, mask


class Test397(unittest.TestCase):
    def test_cover_population(self):
        # Build every earlier DAG from a topological order and a subset of
        # ten forward edges. Add and reduce as graphs, without antichains.
        initial = set()
        for order in permutations(range(4)):
            arcs = tuple(combinations(order + (4,), 2))
            for mask in range(1024):
                initial.add(
                    encode(close(a for i, a in enumerate(arcs) if mask >> i & 1))
                )
        generated = set()
        for c in initial:
            old = reduced(graph(c))
            for x in range(4):
                if (x, 4) not in graph(c):
                    requested = old | {(x, 4)}
                    new = close(requested)
                    if reduced(new) == requested:
                        generated.add((c, encode(new), x))
        self.assertEqual(generated, set(structures()))

    def test_full_schedules(self):
        # All labelled endpoints, without assuming that the symmetry is exact.
        for key in sorted({k for xy in pairs(None, False) for k in xy}):
            self.assertEqual(evaluate(key), simulate(key), key)

    def test_relabel(self):
        # Re-labelling the right side separately changes the tolerance as well.
        pair = "0000000-1-AAAAA", "0000200-1-AAAAA"
        self.assertIn(pair, pairs())
        wrong = single(pair[1])[0]
        self.assertEqual(wrong, "0000010-2-AAAAA")
        self.assertNotIn((pair[0], wrong), pairs())

    def test_preexisting_examples(self):
        self.assertIn(("0000004-d-DDDDD", "0000014-d-DDDDD"), targets())
        before = "0000010-0-DDDDD"
        after = "0004010-0-DDDDD"
        self.assertEqual(prediction(before, after), (False, False, False))
        self.assertTrue(distinguished(before, 2))
        self.assertFalse(distinguished(after, 2))
        # Same parent sets as above but tolerate the two direct parents.
        self.assertIn(("0000010-5-DDDDD", "0004010-5-DDDDD"), targets())
        self.assertEqual(evaluate("0000210-0-DDDDD")[1], 0)


if __name__ == "__main__":
    unittest.main()
