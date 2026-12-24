"""Small independent truth tables, malformed graphs, and post-count comparisons."""

import gzip
import json
import unittest
from copy import deepcopy
from itertools import product

from audit360 import V, records, recount

# Two codes for x=1, one permitting b and the other c. The suffix order is intentional.
CROSS = [
    ["x.0", "b", "x.1", "c"],
    {"x": [0, 1, 2, 1], "b": [0, 1], "c": [0, 1]},
    ["FALSE", "TRUE"],
    [5, 6],
    [
        [3, -1, -2],
        [2, -1, 0],
        [2, -1, -2],
        [1, -1, 1],
        [1, -1, 2],
        [0, 3, -1],
        [0, 4, 1],
    ],
]


def truth_diagram(mask, order, codes):
    """Bottom-up reduction of a complete binary truth table."""
    layer = [-2 if (mask >> k) & 1 else -1 for k in range(1 << len(order))]
    nodes = []
    for slot in reversed(range(len(order))):
        out = []
        for a, b in zip(layer[::2], layer[1::2], strict=True):
            if a == b:
                out.append(a)
                continue
            row = [slot, a, b]
            if row not in nodes:
                nodes.append(row)
            out.append(nodes.index(row))
        layer = out
    return [order, codes, ["FALSE", "TRUE"], layer * 2, nodes]


class Small(unittest.TestCase):
    def test_partial_overlap(self):
        r = recount(CROSS)
        self.assertEqual((r["initial"], r["reachable"], r["domain"]), ("1", "3", "12"))
        self.assertEqual(r["reachable_bitstrings"], "4")
        self.assertGreater(r["nontrivial_union_pairs"], 0)

    def test_crossing_by_direct_enumeration(self):
        # Every nonempty predicate on 3 bits. Two independently aliased variables on 4 bits.
        for width, masks in [(3, range(1, 256)), (4, range(1, 65536, 251))]:
            if width == 3:
                order = ["x.0", "b", "x.1"]
                codes = {"x": [0, 1, 2, 1], "b": [0, 1]}
            else:
                order = ["x.0", "y.1", "x.1", "y.0"]
                codes = {"x": [0, 1, 2, 1], "y": [0, 0, 1, 2]}
            for mask in masks:
                expected = set()
                for index, bits in enumerate(product((0, 1), repeat=width)):
                    if mask & (1 << index):
                        x = [0, 1, 2, 1][2 * bits[0] + bits[2]]
                        y = (
                            bits[1]
                            if width == 3
                            else [0, 0, 1, 2][2 * bits[1] + bits[3]]
                        )
                        expected.add((x, y))
                got = recount(truth_diagram(mask, order, codes))
                self.assertEqual(int(got["reachable"]), len(expected), (width, mask))
                self.assertEqual(int(got["reachable_bitstrings"]), mask.bit_count())

    def test_unused_bits_are_free_not_removed(self):
        free = [f"b{i}" for i in range(13)]
        record = [
            ["x.1", *free, "x.0"],
            {"x": [0, 2, 1, 1], **{k: [0, 1] for k in free}},
            ["FALSE", "TRUE"],
            [0, 0],
            [[14, -1, -2]],
        ]
        got = recount(record)
        self.assertEqual(got["initial"], str(2 * 2**13))
        self.assertEqual(got["without_free_fields"], ["2", "2"])

    def test_malformed(self):
        for section, key, value in [
            (0, 1, "x.1"),
            (0, 1, "absent"),
            (0, 0, "x.3"),
            (1, "x", [0, 1, 2]),
            (1, "x", [0, 1, 4, 1]),
            (1, "b", [1, 0]),
            (2, 0, "TRUE"),
            (3, 0, 6),
            (3, 1, -1),
            (3, 1, 20),
            (4, 0, [3, 5, -2]),
            (4, 0, [3, -1, -1]),
            (4, 6, [0, 4, -3]),
        ]:
            record = deepcopy(CROSS)
            record[section][key] = value
            with (
                self.subTest(section=section, key=key, value=value),
                self.assertRaises(ValueError),
            ):
                recount(record)
        reversed_roots = deepcopy(CROSS)
        reversed_roots[3].reverse()
        with self.assertRaisesRegex(ValueError, "init outside reach"):
            recount(reversed_roots)

    def test_input_or_duplicate_key(self):
        fake = [["actor"], {"actor": [0, 1]}, ["FALSE", "TRUE"], [-2, -2], []]
        with self.assertRaisesRegex(ValueError, "non-state"):
            records(gzip.compress(json.dumps({"case": fake}).encode()))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            records(gzip.compress(b'{"a":[], "a":[]}'))


class Published(unittest.TestCase):
    def test_replay_then_compare(self):
        raw = (V / "v357/graphs.json.gz").read_bytes()
        calculated = records(raw)
        self.assertEqual(calculated, json.loads((V / "v360/results.json").read_bytes()))
        rows = calculated["rows"]
        self.assertEqual(
            (rows["toy"]["initial"], rows["toy"]["reachable"]), ("3", "12")
        )
        # The other reports are read for comparison only after computing all counts.
        forecast = json.loads((V / "v341/forecast.json").read_bytes())["rows"]
        expected = {
            k
            for k in forecast
            if not k.startswith(("22-", "31-wide-", "40-wide-", "48-wide-"))
        }
        self.assertEqual((len(forecast), len(expected)), (46, 36))
        self.assertEqual(set(rows), expected | {"toy"})
        published = json.loads((V / "v357/summary.json").read_bytes())
        panels = [
            pair for panel in published.values() for pair in panel["rows"].items()
        ]
        self.assertEqual(len(panels), len(rows))
        self.assertEqual(set(dict(panels)), set(rows))
        graphs = json.loads(gzip.decompress(raw))
        fields = [
            "bits",
            "nodes",
            "projection",
            "domain",
            "initial",
            "reachable",
            "initial_bitstrings",
            "reachable_bitstrings",
        ]
        for k, ref in panels:
            row = rows[k]
            self.assertEqual(
                {f: row[f] for f in fields}, {f: ref[f] for f in fields}, k
            )
            if k != "toy":
                self.assertEqual(row["initial"], "180")
                self.assertEqual(row["reachable"], forecast[k]["states"], k)
                self.assertEqual(
                    {v for v in graphs[k][1] if v.startswith("pc_j")},
                    {f"pc_j{j}" for j in range(forecast[k]["h"] + 2)},
                    k,
                )
                self.assertEqual(
                    row["free_fields"],
                    {
                        "activity_r0": 3,
                        "conclusion_literals": 2,
                        "event_literals": 5,
                        "repository_default_write": 2,
                    },
                )
            self.assertEqual(ref["display"] == "inf", k.startswith("48-chain-"))
        self.assertEqual(
            [rows[f"48-chain-{k}"]["reachable"] for k in "KR"], ["461520", "461700"]
        )


if __name__ == "__main__":
    unittest.main()
