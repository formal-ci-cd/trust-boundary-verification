"""Fast offline checks. No archive or analyzer required."""

import tempfile
import unittest
from collections import Counter
from pathlib import Path

from controls import design, guards, manifest
from pairs import HERE, pairs, read, syntax


class Test153(unittest.TestCase):
    def test_bindings(self):
        with tempfile.TemporaryDirectory() as tmp:
            docs = {}
            for key, data in {
                "x": "name: same\non: pull_request",
                "y": "name: same\non: push",
                "z": "name: Unique\non: pull_request_review",
                "r": "name: R\non: {workflow_run: {workflows: [R, Unique, Unique, same, missing]}}",
                "broken": "name: another\nname: duplicate",
            }.items():
                file = Path(tmp) / key
                file.write_text(data + "\njobs: {}\n")
                docs[key] = file
            meta = syntax(docs)
        self.assertIsNone(meta["broken"])
        c = Counter()
        [(s, r, flags)] = list(pairs(meta, c))
        self.assertEqual((s, r), ("z", "r"))
        self.assertFalse(any(flags.values()))
        self.assertEqual(
            [c[k] for k in ("references", "self", "ambiguous", "not_in_bundle")],
            [4, 1, 1, 1],
        )

    def test_expected(self):
        result = read(HERE / "results.json")
        for series, fn in [("controls", design), ("guards", guards)]:
            obj = result[series]
            m = manifest(fn)
            self.assertEqual(obj["rows"].keys(), m.keys())
            self.assertEqual({r["scanner"] for r in m.values()}, obj["scans"].keys())
            for n, row in obj["rows"].items():
                self.assertEqual(row["scanner"], m[n]["scanner"])
                self.assertEqual(row["expected"], m[n]["expected"])
                self.assertEqual(row["ctl"], row["expected"])
                self.assertEqual(row["ctl"], row["staged"])
        guards_out = result["guards"]
        self.assertEqual(len(guards_out["scans"]), 4)
        self.assertTrue(
            all(
                v == next(iter(guards_out["scans"].values()))
                for v in guards_out["scans"].values()
            )
        )
        self.assertEqual(guards_out["table"]["ctl_P2"], {"TP": 1, "TN": 3})
        self.assertEqual(result["controls"]["table"]["ctl_P2"], {"TP": 4, "TN": 5})

    def test_populations(self):
        result = read(HERE / "results.json")
        self.assertEqual(len(result["public"]["pairs"]), 6)
        self.assertTrue(
            all(v["p2_label"] is None for v in result["public"]["pairs"].values())
        )
        for r in result["assembly"]["groups"].values():
            self.assertEqual(r["flat"] + r.get("rejected", 0), r["pairs"])
            self.assertEqual(r["flat"], r["two_runs"])
            self.assertEqual(r["references"], r["pairs"] + r["not_in_bundle"])
        self.assertEqual(sum(result["roots"]["sample"].values()), 1000)
        self.assertEqual(result["roots"]["changed"], {})


if __name__ == "__main__":
    unittest.main()
