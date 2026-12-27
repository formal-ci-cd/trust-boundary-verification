"""Offline integrity checks, including negative controls for unlabeled and duplicate units."""

import csv
import json
import unittest
from collections import Counter

from verify532 import D, check


class Packet(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads((D / "summary.json").read_bytes())

    def test_base(self):
        counts = check(self.doc)
        self.assertEqual(counts["sample/all/same_revision/flat"], 19)
        self.assertEqual(counts["registry/all/same_revision/flat"], 6)
        self.assertTrue(self.doc["roots"]["same_role_totals_as_v404"])

    def test_no_double_count(self):
        self.doc["profiles"].append(self.doc["profiles"][0])
        with self.assertRaises(ValueError):
            check(self.doc)

    def test_missing_reference_not_dropped(self):
        self.doc["sample"]["siblings"]["not_in_bundle"] -= 1
        with self.assertRaises(ValueError):
            check(self.doc)

    def test_respondents_not_invented(self):
        self.doc["sample_units"]["independent_boundary_labels"] = 23
        with self.assertRaises(ValueError):
            check(self.doc)

    def test_blank_ballots(self):
        with (D / "ballot.csv").open(encoding="utf-8", newline="") as f:
            rows = list(csv.reader(f))
        cols = rows.pop(0)
        self.assertEqual(len(cols), 18)
        self.assertEqual(len(rows), 18)
        self.assertTrue(
            all(len(r) == len(cols) and all(r[:9]) and not any(r[9:]) for r in rows)
        )
        self.assertEqual(
            {tuple(r[:2]) for r in rows},
            {(f"C{i:02}", v) for i in range(1, 10) for v in ("前", "後")},
        )
        self.assertEqual(
            Counter(r[4] for r in rows), Counter({"対応": 6, "未確定": 10, "別枠": 2})
        )
        self.assertEqual(sum(r[5:7] == ["含む", "両側あり"] for r in rows), 2)


if __name__ == "__main__":
    unittest.main()
