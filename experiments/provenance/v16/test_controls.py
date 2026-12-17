"""Negative controls for the study, independent of the Rust regression tests."""

import tempfile
import unittest
from pathlib import Path

from checker16 import decode
from finite import reference
from input_projection import project
from results import records
from scan import write

GOOD = """NuSMV > BEGIN_initial_V16
-- invariant !v16_initial   is false
NuSMV > END_initial_V16
NuSMV > BEGIN_member_V16
-- invariant !v16_member is true
NuSMV > END_member_V16
"""
SMV = """  upload_j0_s1_input_empty := (upload_j0_s1_empty & !(FALSE));
TRANS actor = 1 -> !upload_j0_s1_input_empty
CTLSPEC NAME no_upload_j0_s1_input_empty := AG !upload_j0_s1_input_empty;
"""
GUARD = [
    {
        "input_empty": "upload_j0_s1_input_empty",
        "empty": "upload_j0_s1_empty",
        "job": 0,
        "assumed": True,
    }
]


class Controls(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(
            decode(GOOD, ["member", "initial"], 0),
            {"member": "unreachable", "initial": "reach"},
        )

    def test_missing_initial_or_invalid_diagnostics(self):
        for log, status in [
            (GOOD, "timeout"),
            (GOOD, 1),
            (GOOD + "\nTYPE ERROR", 0),
            (GOOD.replace("false", "true"), 0),
            (GOOD.split("END_initial")[0], 0),
            (GOOD.replace("END_initial", "BEGIN_initial"), 0),
        ]:
            with self.subTest(log=log, status=status):
                self.assertEqual(
                    set(decode(log, ["member", "initial"], status).values()),
                    {"unknown"},
                )

    def test_wrong_question_and_extra_answer(self):
        for wrong in [
            "-- invariant !v16_extra is true",
            "-- invariant !v16_member is false",
            "-- no proof or counterexample found with bound 2",
        ]:
            self.assertEqual(
                decode(
                    GOOD.replace("-- invariant !v16_member is true", wrong),
                    ["member", "initial"],
                    0,
                )["member"],
                "reach" if wrong.endswith("false") else "unknown",
            )
        log = GOOD.replace(
            "END_member_V16", "-- invariant !v16_member is false\nEND_member_V16"
        )
        self.assertEqual(decode(log, ["member", "initial"], 0)["member"], "unknown")

    def test_duplicate_rows_rejected(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            write(root / "all.json", [{"key": "dev-001", "mode": "strict"}] * 2)
            with self.assertRaises(ValueError):
                records(root)
            with self.assertRaises(FileExistsError):
                write(root / "all.json", [])

    def test_guard_cannot_be_replaced(self):
        self.assertEqual(project(SMV, GUARD), ([], 0))
        for wrong in [
            SMV.replace(" & ", " | "),
            SMV.replace("actor = 1", "actor = 2"),
            SMV.replace("!(FALSE)", "!(TRUE) | (TRUE)"),
        ]:
            with self.assertRaises(ValueError):
                project(wrong, GUARD)

    def test_prefix_vs_completed_execution(self):
        ordinary = reference("make", False, False, False, True)
        self.assertEqual(ordinary["empty"], "reach")
        self.assertEqual(ordinary["missed"], "unreachable")
        self.assertEqual(ordinary["early"], "reach")
        self.assertEqual(
            reference("write", False, True, False, True)["early"], "unreachable"
        )


if __name__ == "__main__":
    unittest.main()
