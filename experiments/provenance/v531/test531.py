"""Negative controls for the archived terminal observations."""

import unittest
from copy import deepcopy

from verify531 import D, check_row, evaluate, read_file, validate_record


class Tamper(unittest.TestCase):
    def test_recount(self):
        self.assertEqual(evaluate(), (D / "pairs.tsv").read_text())

    def test_identity(self):
        old = read_file(D / "observed.json")["pairs"]["overwrite"]
        for key, val in [
            ("downloads", {"note": "send@1"}),
            ("markers", {"note": "NOTE-A"}),
            ("deleted", []),
            ("linked_by_run_id", False),
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_record("overwrite", {**old, key: val})

    def test_probe(self):
        old = read_file(D / "records.json")["rows"]["base-0-0"]
        for key, field, value in [
            ("settings", "repository_default_write", True),
            ("positive", "joint", False),
            ("positive", "other", 0),
            ("definitions", "joint", old["definitions"]["selection"]),
            ("definitions", "other", "FALSE"),
            ("verification", "ctl_nonempty", False),
            ("verification", "deadlock_free", False),
            ("verification", "invariants", {}),
            ("verification", "exit_code", 1),
        ]:
            altered = deepcopy(old)
            altered[key][field] = value
            with self.subTest(key=key, field=field), self.assertRaises(ValueError):
                check_row(altered, "base", False, False, 531)
        with self.assertRaises(ValueError):
            check_row(old, "base", False, True, 531)


if __name__ == "__main__":
    unittest.main()
