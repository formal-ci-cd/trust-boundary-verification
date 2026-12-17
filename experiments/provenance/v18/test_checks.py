"""Negative controls for observations and adopted answers. No solver is needed."""

import unittest

import assess
import history
import prefix
import recipes


class Checks(unittest.TestCase):
    def test_prefix(self):
        log = """FROM_a_18
-- specification  G !v18_probe_a is false
  -> State: 3.1 <-
    v18_probe_a = FALSE
  -> Input: 3.2 <-
  -> State: 3.2 <-
    v18_probe_a = TRUE
TO_a_18
"""

        def read(v, ok=True):
            return prefix.decode(v, ["a"], 1, ok)["a"]

        self.assertEqual(read(log), 1)
        self.assertIsNone(read(log, False))
        for broken in (
            log + log,
            log + "TYPE ERROR",
            log.replace("3.1", "1.1"),
            log.replace("3.2", "3.3"),
            log.replace("TRUE", "FALSE"),
            log.replace("TO_a", "TO_b"),
            log.replace("FALSE", "TRUE"),
        ):
            self.assertIsNone(read(broken))

    def test_wrong_property(self):
        cmd = """read_model -i q.smv
go_bmc
echo BEGIN_initial_V16
check_invar_bmc_inc -a zigzag -k 32 -p "!v16_initial"
echo END_initial_V16
echo BEGIN_choice_V16
check_invar_bmc_inc -a zigzag -k 32 -p "!v16_choice"
echo END_choice_V16
quit
"""
        keys = ["initial", "choice"]
        self.assertEqual(recipes.parse(cmd, keys, 32, False), keys)
        for altered in (
            cmd.replace("!v16_choice", "!v16_initial"),
            cmd.replace("!v16_choice", "v16_choice"),
            cmd.replace("-k 32", "-k 2"),
            cmd.replace("END_initial", "END_choice"),
            cmd.replace("choice", "initial"),
            cmd.replace("q.smv", "other.smv"),
            cmd.replace("go_bmc", "go_bmc\nreset"),
            cmd.replace("quit", "quit -x"),
        ):
            with self.assertRaises(ValueError):
                recipes.parse(altered, keys, 32, False)

    def test_conflicts(self):
        record = {"a": {"answer": "unknown", "sources": []}}
        assess.update(record, {"a": "reach"}, "r1")
        for ans, label in [("reach", "r1"), ("unreachable", "r2"), ("invalid", "r3")]:
            with self.assertRaises(ValueError):
                assess.update(record, {"a": ans}, label)

    def test_history(self):
        meta = {
            "object_receipts": [{"job": 0, "step": 0, "received": "received"}],
            "opaque_reads": {
                "sites": [
                    {
                        "job": 0,
                        "step": 1,
                        "shared_read": "used",
                        "shared_not_read": "declined",
                    }
                ]
            },
        }
        log = """  -> State: 2.1 <-
    received = FALSE
    used = FALSE
    declined = FALSE
    outcome_j0_s1 = v70656e64696e67
  -> State: 2.2 <-
    received = TRUE
  -> State: 2.3 <-
    outcome_j0_s1 = v73756363657373
    used = TRUE
"""
        self.assertEqual(history.events(meta, log)[0]["result"], "read")
        self.assertEqual(
            history.events(meta, log.replace("used = TRUE", ""))[0]["result"], "missing"
        )
        self.assertFalse(history.events(meta, log.replace("received = TRUE", "")))
        self.assertFalse(
            history.events(meta, log.replace(history.SUCCESS, "v736b6970706564"))
        )
        self.assertFalse(
            history.events(
                meta,
                log.replace("received = TRUE", "").replace(
                    "used = TRUE", "received = TRUE"
                ),
            )
        )
        with self.assertRaises(ValueError):
            history.events(meta, log + "    declined = TRUE\n")
        meta["object_receipts"][0]["job"] = 1
        self.assertFalse(history.events(meta, log))


if __name__ == "__main__":
    unittest.main()
