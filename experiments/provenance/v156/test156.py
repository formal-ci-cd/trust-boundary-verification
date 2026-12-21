"""Quick protocol, form, and dependency checks without any model checker."""

import hashlib
import json
import unittest
from itertools import product

from check import PIN
from compare import decide, target_ids
from fixtures156 import artifacts, bits, plan


class Properties(unittest.TestCase):
    def test_cohort(self):
        body = json.dumps(plan(), sort_keys=True, indent=2) + "\n"
        self.assertEqual(hashlib.sha256(body.encode()).hexdigest(), PIN)

    def test_definition_change(self):
        for key, files, label in artifacts():
            self.assertEqual(
                {1}, target_ids(files["source.yml"], files["reader.yml"]), key
            )
            self.assertFalse(label["stages"][1] == "1" and not label["any_saved"])
            self.assertNotIn("01", label["stages"])
            with self.assertRaises(ValueError):
                target_ids(
                    files["source.yml"],
                    files["reader.yml"].replace(b"name: receipt", b"name: other"),
                )

    def test_policy(self):
        for v in product([False, True], repeat=4):
            stage = bits(*v)
            if "01" in stage:
                with self.assertRaises(ValueError):
                    decide("deny-restore", stage)
            else:
                self.assertEqual(decide(None, stage), "unspecified")
                self.assertEqual(decide("permit", stage), "permitted")
                self.assertEqual(
                    decide("deny-write-receiver", stage) == "violation", v[3]
                )
                self.assertEqual(decide("deny-restore", stage) == "violation", v[2])
        for x in [None, "????"]:
            self.assertEqual(decide("deny-restore", x), "unknown")


if __name__ == "__main__":
    unittest.main()
