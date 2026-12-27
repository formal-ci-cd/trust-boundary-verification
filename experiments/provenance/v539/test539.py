"""Counterexamples to invalid aggregation and to using each control as independent OSS evidence."""

import unittest
from collections import Counter
from copy import deepcopy

from design539 import VARIANTS, D, key, validate
from measure539 import answers
from score539 import load, score, table


class Controls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = load(D / "measure.json")
        cls.n = load(D / "normal.json")
        cls.t = load(D / "timed.json")
        cls.static = load(D / "static.json")

    def test_factor_counts(self):
        reg = validate()
        signatures = Counter(
            tuple(sorted((k, h) for k, h in v["sha"].items() if k.endswith(".yml")))
            for v in reg.values()
        )
        self.assertEqual(Counter(signatures.values()), {2: 192})
        truths = Counter(k for x in reg.values() for k, v in x["expected"].items() if v)
        self.assertEqual(
            [truths[k] for k in ["restored", "external", "boundary"]], [48, 24, 12]
        )

    def test_mutations(self):
        k = "post-either-1111"
        for name in ("boundary", "terminal_tuple", "restored1"):
            alt = deepcopy(self.r)
            alt["rows"][k]["reach"][name] = False
            self.assertEqual(score(alt, self.n, self.t)["discrepancies"], [[k, name]])
        alt = deepcopy(self.r)
        alt["rows"][k] = {"status": "unknown"}
        out = score(alt, self.n, self.t)["grades"]
        self.assertEqual(
            (
                out["external/unresolved"],
                out["external/boundary/TP"],
                out["external/boundary/TN"],
            ),
            (1, 11, 180),
        )

    def test_malformed(self):
        for change in ("omitted", "typed", "duplicate"):
            record = {
                "status": "completed",
                "initial_states_nonempty": True,
                "ctl_initial_states_nonempty": True,
                "answers_only": True,
                "exit_code": 0,
            }
            one = {"expression": "AG !obs_x", "value": False}
            record["properties"] = {
                "omitted": [],
                "typed": [{**one, "value": 0}],
                "duplicate": [one, one],
            }[change]
            with self.assertRaises(ValueError):
                answers(record, b"No deadlock state exists", {"p_x": "AG !obs_x"})

    def test_scanner_omission(self):
        alt = deepcopy(self.static)
        del alt["records"]["once-either-1111"]
        with self.assertRaises(ValueError):
            table(self.r, alt)

    def test_matched_changes(self):
        # Outcomes differ by one controlled edit; compare the complete rules and positions.
        for m in ("once", "warn", "conflict", "post"):
            k0 = key(m, "either", *VARIANTS["base"], True)
            for edit, bits in VARIANTS.items():
                k = key(m, "either", *bits, True)
                values = self.r["rows"][k]["reach"]
                self.assertEqual(
                    (values["boundary"], values["restored"]),
                    (edit == "base", edit in ("base", "read")),
                )
                self.assertEqual(
                    self.static["records"][k]["alerts"],
                    self.static["records"][k0]["alerts"],
                )
                self.assertEqual(
                    self.static["inputs"][k]["hashes"]["source.yml"],
                    self.static["inputs"][k0]["hashes"]["source.yml"],
                )


if __name__ == "__main__":
    unittest.main()
