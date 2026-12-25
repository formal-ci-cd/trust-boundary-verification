"""Make sure a separately plausible receipt in the wrong run does not pass the chronology check."""

import unittest
from copy import deepcopy

from select410 import SUCCESS, receipt


class Chronology(unittest.TestCase):
    def setUp(self):
        self.meta = {
            "ir": {
                "jobs": [{"run": 0}, {"run": 1, "permissions": {"contents": "write"}}]
            },
            "objects": [
                {"id": "o", "name": "report", "cache": False, "job": 0, "step": 1}
            ],
            "object_receipts": [
                {
                    "object": "o",
                    "job": 1,
                    "step": 0,
                    "received": "r",
                    "untrusted": "r_u",
                    "destination": "out",
                }
            ],
        }
        send = {"o": "TRUE", "o_untrusted": "TRUE", "outcome_j0_s1": SUCCESS}
        recv = {
            "r": "TRUE",
            "r_pr_restored": "TRUE",
            "r_u": "TRUE",
            "outcome_j1_s0": SUCCESS,
            **{"file_j1_v6f7574" + n: "TRUE" for n in ("", "_untrusted", "_shared")},
        }
        initial = {
            k: ("v70656e64696e67" if k.startswith("outcome") else "FALSE")
            for k in send | recv
        }
        self.states = [
            {"values": initial},
            {"values": initial | send},
            {"values": initial | send},
            {"values": initial | send | recv},
        ]

    def test_receipt(self):
        self.assertEqual(
            receipt(self.meta, self.states, True), ["o", 0, 1, 1, "write", 1, 3]
        )

    def test_lost_or_misordered(self):
        for i, k, t in [
            (1, "outcome_j0_s1", "FALSE"),
            (2, "o", "FALSE"),
            (2, "o_untrusted", "FALSE"),
            (2, "r", "TRUE"),
            (3, "file_j1_v6f7574_shared", "FALSE"),
            (3, "outcome_j1_s0", "FALSE"),
        ]:
            states = deepcopy(self.states)
            states[i]["values"][k] = t
            with self.assertRaises(ValueError):
                receipt(self.meta, states, True)

    def test_permission(self):
        self.meta["ir"]["jobs"][1]["permissions"]["contents"] = "read"
        self.assertEqual(receipt(self.meta, self.states, False)[4], "read")
        with self.assertRaises(ValueError):
            receipt(self.meta, self.states, True)

    def test_wrong_source(self):
        self.meta["object_receipts"][0]["object"] = "other"
        with self.assertRaises(ValueError):
            receipt(self.meta, self.states, True)


if __name__ == "__main__":
    unittest.main()
