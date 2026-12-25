"""Counterexamples to substituting job conclusions, marginal outcomes, and unselected steps."""

import unittest

from project401 import normalize


class Check(unittest.TestCase):
    def test_tolerated_failure_and_first_writer(self):
        self.assertEqual(normalize(["SSSSSSKSFSFS10"]), {("SSSSSSK", "SFSFS", "R")})

    def test_skip_code_requires_job_skip(self):
        self.assertEqual(
            normalize(["SSSSKKFSFSFP00", "SSSSKKFSFSFK00"]), {("SSSSKKF", "SFSFK", "-")}
        )
        for raw in ("SSSSSKFSFSFP00", "SSSSKKFSFSFS00", "SSSSKKFSFSFP11"):
            self.assertIn("?", str(normalize([raw])))

    def test_joint_not_cartesian(self):
        rows = normalize(["SSSSSSKSFSFS10", "SFSSSKSSFSFS01"])
        self.assertEqual(len(rows), 2)
        self.assertNotIn(("SSSSSSK", "SFSFS", "W"), rows)


if __name__ == "__main__":
    unittest.main()
