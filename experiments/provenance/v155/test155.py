import csv
import tempfile
import unittest
from pathlib import Path

from packet import COLUMNS
from review import consensus, load_sheet
from score155 import OBJECTS, decode, metrics


class Acceptance(unittest.TestCase):
    def test_reference(self):
        self.assertEqual(metrics([("1", "?"), ("?", "0")])["FN"], 0)
        self.assertIsNone(metrics([("0", "0")])["recall"])
        self.assertIsNone(metrics([("1", "0")])["precision"])
        self.assertEqual(metrics([("0", "1"), ("1", "1")])["precision"], 0.5)

    def test_review(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp) / "r.csv"

            def sheet(*updates):
                with p.open("w", newline="") as f:
                    writer = csv.DictWriter(f, fieldnames=COLUMNS)
                    writer.writeheader()
                    for row in updates:
                        writer.writerow({"item": "X", "unit_hash": "abc", **row})
                return load_sheet(p, {"X": "abc"})

            a = {
                "reviewer": "r1",
                "prior_knowledge": "no",
                "label": "no",
                "setting_evidence": "S1",
                "blocker_evidence": "E1",
            }
            b = {**a, "reviewer": "r2"}
            good = sheet(a)
            for rows in [
                [],
                [a, a],
                [{**a, "unit_hash": "def"}],
                [{**a, "blocker_evidence": ""}],
                [{**a, "label": "yes"}],
            ]:
                with self.assertRaises(ValueError):
                    sheet(*rows)
            with self.assertRaises(ValueError):
                dict(consensus(good, good))
            for other, expected in [
                ({}, "pending"),
                (b, "no"),
                ({**b, "label": "unknown", "note": "U"}, "disagreement"),
                ({**b, "prior_knowledge": "yes"}, "nonblind"),
                ({**b, "setting_evidence": "S2"}, "different_settings"),
            ]:
                self.assertEqual(dict(consensus(good, sheet(other)))["X"], expected)

    def test_logs(self):
        text = ""
        for name, s in zip(
            ("INITIAL", "CONTEXT", "SAVED", "TARGET", "WRITE"),
            ["tbv_initial_probe", *OBJECTS],
            strict=True,
        ):
            text += f"TBV_WINDOW_{name}\n-- invariant !{s} is false\n"
        text += "TBV_WINDOW_DONE\n--- safety-only commands ---"
        self.assertEqual(decode(text), "1111")
        for bad in [
            text.replace("WINDOW_DONE", "WINDOW_SAVED"),
            text.replace("is false", "is true", 1),
            text.replace("pr_object_available", "pr_object_restored"),
            "TYPE ERROR\n" + text,
            text.replace("WINDOW_DONE", "WINDOW_DONE\nTBV_WINDOW_DONE"),
        ]:
            with self.assertRaises(ValueError):
                decode(bad)


if __name__ == "__main__":
    unittest.main()
