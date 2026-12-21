"""Synthetic tests only. Never overwrite or prefill an assessor's real worksheet."""

import csv
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v155"))
from packet import COLUMNS
from review import consensus, load_sheet


class Review(unittest.TestCase):
    def form(self, reviewer, **edits):
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "example.csv"
            row = {
                "item": "demo",
                "unit_hash": "sample",
                "reviewer": reviewer,
                "prior_knowledge": "no",
                "label": "yes",
                "setting_evidence": "conditions",
                "save_evidence": "creation",
                "receipt_evidence": "receipt",
                "same_object_evidence": "lineage",
            }
            row.update(edits)
            with p.open("w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=COLUMNS)
                w.writeheader()
                w.writerow(row)
            return load_sheet(p, {"demo": "sample"})

    def test_agreement(self):
        for value in ["yes", "no", "unknown", "out_of_scope"]:
            args = {"label": value}
            if value == "no":
                args["blocker_evidence"] = "exclusion"
            if value in ["unknown", "out_of_scope"]:
                args["note"] = "limited"
            self.assertEqual(
                dict(consensus(self.form("a", **args), self.form("b", **args))),
                {"demo": value},
            )

    def test_pending_disagreement_and_settings(self):
        a = self.form("a")
        for b, expected in [
            (({"demo": None}, set()), "pending"),
            (self.form("b", label="unknown", note="insufficient"), "disagreement"),
            (self.form("b", prior_knowledge="yes"), "nonblind"),
            (self.form("b", setting_evidence="other"), "different_settings"),
        ]:
            self.assertEqual(dict(consensus(a, b)), {"demo": expected})

    def test_invalid(self):
        with self.assertRaises(ValueError):
            dict(consensus(self.form("A"), self.form("a")))
        for kw in [
            {"same_object_evidence": ""},
            {"save_evidence": " "},
            {"receipt_evidence": ""},
            {"label": "no"},
            {"unit_hash": "different"},
            {"prior_knowledge": ""},
            {"blocker_evidence": "inconsistent"},
        ]:
            with self.assertRaises(ValueError):
                self.form("a", **kw)


if __name__ == "__main__":
    unittest.main()
