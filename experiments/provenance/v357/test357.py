"""Exhaustive checks on all truth tables of a two-bit enum and a Boolean."""

import gzip
import unittest
from copy import deepcopy
from itertools import product

from decision357 import blocks, count, measure, parse
from recount357 import BASE, read


def mock(order, mask):
    tree = []

    def add(index, bits):
        if index == 3:
            return -2 if mask & (1 << bits) else -1
        lo, hi = add(index + 1, bits * 2), add(index + 1, bits * 2 + 1)
        if lo == hi:
            return lo
        tree.append([index, lo, hi])
        return len(tree) - 1

    root = add(0, 0)
    domain = {"x": [0, 1, 2, 2], "b": [0, 1]}
    accepted = set()
    for n, bits in enumerate(product((0, 1), repeat=3)):
        if (mask >> n) & 1:
            val = dict(zip(order, bits, strict=True))
            accepted.add((domain["x"][val["x.1"] * 2 + val["x.0"]], val["b"]))
    return root, tree, list(blocks(order, domain)), len(accepted)


class Verify(unittest.TestCase):
    def test_all_truth_tables(self):
        for order in (["x.1", "x.0", "b"], ["x.1", "b", "x.0"], ["b", "x.1", "x.0"]):
            for mask in range(256):
                root, tree, parts, exact = mock(order, mask)
                self.assertEqual(count(tree, root, parts)[0], exact)

    def test_graph_checks(self):
        example = read(gzip.decompress((BASE / "graphs.json.gz").read_bytes()))["toy"]
        for variant in ("rank", "root", "variable", "domain", "terminal", "child"):
            g = deepcopy(example)
            if variant == "rank":
                g[-1][0][0] = 6
            elif variant == "root":
                g[3][0] = 99
            elif variant == "variable":
                g[0][1] = g[0][0]
            elif variant == "domain":
                g[1]["x"].pop()
            elif variant == "terminal":
                g[2].reverse()
            else:
                g[-1][1][2] = 1
            with self.assertRaises(ValueError):
                measure(g)

    def test_complement(self):
        with self.assertRaises(ValueError):
            parse('"f" -> "a" [style = dotted];')


if __name__ == "__main__":
    unittest.main()
