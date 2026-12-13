"""Offline checks for the measurement parser. Run with Python 3.11 and NuSMV on PATH."""
import tempfile
import unittest
from pathlib import Path

from xeon import size, summarize

GOOD = """ENCODED
BUILT
BDD nodes allocated: 210
FSM
The transition relation is total.
SEED
-> State: 1.1 <-
PICKED
LEFT_transfer
-- specification AG !transfer  is false
RIGHT_transfer
COMPLETE
BDD nodes allocated: 238
reachable states: 64 (2^6) out of 256 (2^8)
COUNTED
"""


class TestMeasurements(unittest.TestCase):
    def test_complete(self):
        r = summarize(GOOD, ["transfer"], None)
        self.assertEqual(r["answers"], {"transfer": True})
        self.assertEqual(r["bdd_samples"], [210, 238])
        self.assertEqual(r["reachable"], "64")

    def test_missing_or_wrong_answers(self):
        for change in ["total", "-> State: 1.1 <-", "LEFT_transfer", "AG !transfer", "RIGHT_transfer", "COMPLETE"]:
            self.assertNotIn("answers", summarize(GOOD.replace(change, "invalid"), ["transfer"], None))
        self.assertNotIn("answers", summarize("TYPE ERROR\n" + GOOD, ["transfer"], None))
        self.assertNotIn("answers", summarize(GOOD, ["transfer"], "process-error"))

    def test_timeout_is_not_false(self):
        self.assertNotIn("answers", summarize(GOOD.split("COMPLETE")[0], ["transfer"], "timeout"))
        r = summarize(GOOD.split("reachable")[0], ["transfer"], "timeout")
        self.assertEqual(r["answers"], {"transfer": True})
        self.assertEqual(r["count_status"], "timeout")
        self.assertIsNone(r["reachable"])

    def test_upper_bound_excludes_inputs(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "example.smv"
            p.write_text("FROZENVAR\n  f : boolean;\nIVAR\n  u : 0..31;\nVAR\n  v : {a,b,c};\n  n : 0..2;\n")
            self.assertEqual(size(p)["upper"], "18")
            p.write_text("VAR\n  unhandled : array 1..3 of boolean;\n")
            with self.assertRaises(ValueError):
                size(p)


if __name__ == "__main__":
    unittest.main()
