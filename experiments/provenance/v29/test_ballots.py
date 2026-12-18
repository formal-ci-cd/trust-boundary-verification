"""Use ephemeral mock answers, never counted as researcher labels."""

import csv
import tempfile
import unittest
from pathlib import Path

import ballots


class Review(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.dir = Path(scratch.name)

    def mock(self, name, edits=None, delete=False, duplicate=False):
        dest = self.dir / name
        rows = []
        for item, pin in ballots.inventory().items():
            row = dict.fromkeys(ballots.FIELDS, "unknown")
            row.update(
                item=item,
                input_sha256=pin,
                path_id="test",
                policy="test",
                assumptions="test",
                reviewer=name,
                prior_knowledge="known",
                change="na",
                evidence="TEST",
            )
            rows.append(row)
        if edits:
            rows[0].update(edits)
        if delete:
            rows.pop()
        if duplicate:
            rows.append(rows[-1])
        with dest.open("w", newline="") as f:
            wr = csv.DictWriter(f, fieldnames=ballots.HEADER)
            wr.writeheader()
            wr.writerows(rows)
        return dest

    def test_blank(self):
        blank = self.dir / "empty"
        ballots.emit(blank)
        self.assertEqual(blank.read_bytes(), (ballots.HERE / "ballot.csv").read_bytes())
        with self.assertRaises(ValueError):
            ballots.parse(blank)

    def test_multiple_inputs(self):
        a = self.mock("a")
        mismatch = self.mock("b", {"assumptions": "other"})
        for peer in [
            mismatch,
            a,
            self.mock("c", delete=True),
            self.mock("d", duplicate=True),
        ]:
            with self.assertRaises(ValueError):
                ballots.compare(a, peer)

    def test_guard(self):
        for edit in [
            {"joint_l2": "yes"},
            {"effect_l3": "yes"},
            {"joint_l2": "no"},
            {"read": ""},
            {"restore": "N"},
            {"change": "yes"},
            {"input_sha256": "wrong"},
        ]:
            with self.assertRaises(ValueError):
                ballots.parse(self.mock("x", edit))

    def test_unknown_not_agreement(self):
        a = self.mock("a")
        stats = ballots.compare(a, self.mock("b", {"read": "yes"}))
        self.assertFalse(stats["adjudicated"])
        self.assertEqual(stats["fields"]["joint_l2"]["both_determinate_equal"], 0)
        self.assertEqual(len(stats["fields"]["read"]["disagreements"]), 1)


if __name__ == "__main__":
    unittest.main()
