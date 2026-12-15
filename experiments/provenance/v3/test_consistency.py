"""Failure gates and concrete sanity checks for the separate invariant trials."""

import io
import tarfile
import tempfile
import unittest
from pathlib import Path

from activation import activation
from consistency import decode
from consistency_audit import logs
from induction import augment, parse


class Checks(unittest.TestCase):
    first = b"""INITCHECK
-- invariant FALSE   is false
-> State: 1.1 <-
SAVECHECK
-- invariant !v3_inconsistent   is true
LIVE
-- invariant !v3_created   is false
-> State: 2.1 <-
  v3_created = TRUE
COMPLETE
"""

    def test_acceptance(self):
        self.assertEqual(decode(self.first, 0), dict(invariant="proved", existence="present"))
        for original in (b"INITCHECK", b"SAVECHECK", b"State: 1.1", b"FALSE", b"v3_inconsistent"):
            self.assertEqual(decode(self.first.replace(original, b"?"), 0)["invariant"], "unknown")
        for original in (b"v3_created = TRUE", b"COMPLETE", b"!v3_created"):
            self.assertEqual(decode(self.first.replace(original, b"?"), 0)["existence"], "unknown")
        self.assertEqual(decode(self.first + b"TYPE ERROR", 0)["invariant"], "unknown")
        self.assertEqual(decode(self.first * 2, 0)["invariant"], "unknown")
        self.assertEqual(decode(self.first, 139)["invariant"], "unknown")

    def test_timeout_requires_closed_window(self):
        for cut in (b"INITCHECK", b"SAVECHECK", b"LIVE"):
            self.assertEqual(decode(self.first.split(cut)[0], 124)["invariant"], "unknown")
        self.assertEqual(
            decode(self.first.split(b"COMPLETE")[0], 124),
            dict(invariant="proved", existence="unknown"),
        )

    def test_auxiliary_is_not_an_assumption(self):
        m = "  object_0_armed : boolean;\n  v3_inconsistent := ((object_0 & !(outcome_j0_s1 = v73756363657373)));\n"
        x = augment(m)
        self.assertTrue(x.startswith(m + "\nDEFINE\n"))
        self.assertIn("object_0_armed", x[len(m) :])
        self.assertIn("pc_j0 = s0", x)
        self.assertNotIn("pc_j0 = s2", x)
        self.assertNotIn("TRANS", x)
        self.assertNotIn("INVAR", x)
        self.assertIn("v3_not_inductive := (v3_inconsistent |", x)
        with self.assertRaises(ValueError):
            augment(x)

    def test_strength_rejects_a_different_formula(self):
        data = (
            self.first.split(b"LIVE")[0].replace(b"v3_inconsistent", b"v3_not_inductive")
            + b"COMPLETE\n"
        )
        self.assertEqual(parse(data, 0), "proved")
        for term in (b"v3_not_inductive", b"INITCHECK", b"COMPLETE", b"State:", b"SAVECHECK"):
            self.assertEqual(parse(data.replace(term, b"other"), 0), "unknown")
        self.assertEqual(parse(data, 124), "unknown")

    def test_reachable_witness(self):
        data = b"LIVE\n-- specification G !v3_created  is false\n-> State: 1.1 <-\n-> State: 1.2 <-\n object_0 = TRUE\nCOMPLETE\n"
        self.assertEqual(activation(data, 0, 1), "present")
        self.assertEqual(activation(data, 0, 2), "unknown")
        self.assertEqual(activation(data.replace(b"object_0", b"other"), 0, 1), "unknown")
        self.assertEqual(activation(data, 124, 1), "unknown")
        missing = b"LIVE\n-- no counterexample found with bound 2 and no loop\nCOMPLETE\n"
        self.assertEqual(activation(missing, 0, 2), "unconfirmed")

    def test_reject_missing_duplicate_and_extra(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "records.tgz"
            for names in [
                ["1/status"],
                ["1/status", "1/status", "1/solver.log"],
                ["../foo", "1/solver.log"],
            ]:
                with tarfile.open(p, "w:gz") as f:
                    for name in names:
                        entry = tarfile.TarInfo(name)
                        entry.size = 1
                        f.addfile(entry, io.BytesIO(b"x"))
                with self.assertRaises(ValueError):
                    logs(p, [{"id": 1}])


if __name__ == "__main__":
    unittest.main()
