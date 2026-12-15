"""Positive and deliberately invalid controls for decision and evidence gates."""

import unittest
from pathlib import Path

from adjudication import COLUMNS, validate
from audit import keyed
from concrete import execute
from cohort_v3 import load
from deeper import classify
from edge import false_guard, first_edge, original, parse, run

MODEL = """MODULE main
IVAR
  actor : 0..1;
VAR
  pc_j0 : {waiting, s0, done};
  y : boolean;
DEFINE
  unused := actor = 1;
  kept := !y;
INIT kept
ASSIGN
  init(pc_j0) := waiting;
  next(pc_j0) := case
    ((actor = 1 & pc_j0 = s0) & unused) : done;
    (actor = 1 & pc_j0 = waiting) : s0;
    TRUE : pc_j0;
  esac;
  init(y) := FALSE;
  next(y) := y;
TRANS (actor = 1 & pc_j0 = s0) -> unused
CTLSPEC NAME ignored := AG !y;
"""


class Tests(unittest.TestCase):
    def test_guard_grammar(self):
        leaf = "(actor = 1 & pc_j0 = s0)"
        for t in [leaf, "(" + leaf + " & (x | !y))", "((" + leaf + " & !x) & choice = 2)"]:
            self.assertTrue(false_guard(t, {"pc_j0"}), t)
        for t in [
            "!" + leaf,
            "(" + leaf + " | x)",
            "(" + leaf + " & x | y)",
            "(" + leaf + " -> y)",
            "(" + leaf + " & x) | y",
            leaf + " & foo",
            leaf.replace("s0", "waiting"),
            leaf.replace("pc_j0", "pc_j1"),
            "(" + leaf + " & x xor y)",
        ]:
            self.assertFalse(false_guard(t, {"pc_j0"}), t)

    def test_preserve_initial_and_remove_dead_only(self):
        s, count, q = first_edge(MODEL)
        self.assertIn("INIT kept", s)
        self.assertIn("kept := !y", s)
        self.assertNotIn("unused", s)
        self.assertNotIn("CTLSPEC", s)
        self.assertEqual(count, dict(arms=1, definitions=1, implications=1))
        for m in (original(MODEL, q), s):
            self.assertEqual(run(m)[0]["status"], "entered")
        with self.assertRaises(ValueError):
            first_edge(MODEL.replace(":= waiting;", ":= s0;"))

    def test_edge_not_entry(self):
        s, _, q = first_edge(MODEL.replace("= waiting) : s0;", "= waiting) : done;"))
        self.assertEqual(run(s)[0]["status"], "edge-only")

    def test_trace_matching(self):
        log = run(first_edge(MODEL)[0])[1].decode()
        for t in [
            "EDGE",
            "ENTER",
            "END",
            "specification FALSE",
            "State: 2.1",
            "State: 2.2",
            "pc_j0 = s0",
            "X !v3_entered",
        ]:
            self.assertNotEqual(parse(log.replace(t, "missing")), "entered", t)
        self.assertEqual(parse(log + "\nTYPE ERROR"), "diagnostic")
        self.assertNotEqual(classify(log.encode()), 1)

    def test_blank_answers_and_joints(self):
        r = {k: "yes" for k in COLUMNS}
        r.update(input="one", reviewer="A")
        self.assertEqual(len(validate([r], "A", {"one"})), 1)
        for bad in [
            [r, r],
            [dict(r, write="no")],
            [dict(r, policy="")],
            [dict(r, reviewer="B")],
            [dict(r, save="")],
            [dict(r, evidence="")],
            [],
        ]:
            with self.assertRaises(ValueError):
                validate(bad, "A", {"one"})
        with self.assertRaises(ValueError):
            keyed([r, r], "input")

    def test_control_and_effect(self):
        for mode, expected in [("flat", ["amber", "amber"]), ("inverse", ["blue", "amber"])]:
            outputs = [
                execute("artifact", "direct", mode, v, "write")["published"]
                for v in ["amber", "blue"]
            ]
            self.assertEqual(outputs, expected)
        self.assertIsNone(execute("cache", "direct", "inverse", "blue", "read")["published"])

    def test_export(self):
        data = load(Path(__file__).with_name("results.json"))
        a = data["coverage"]
        self.assertEqual(a["ordinary"]["status"], dict(converted=478, rejected=22))
        self.assertEqual(a["structural"]["compared"], 454)
        self.assertEqual(a["structural"]["different"], 0)
        self.assertEqual(a["entry_total"], 477)
        self.assertFalse(a["bounded_remainder"]["s0"])
        self.assertEqual(a["control_only"]["denominator"], 15)
        self.assertEqual(sum(a["missing_after"].values()), 7)
        c = data["comparison"]
        self.assertEqual(c["bdd_sat_new"], 632)
        self.assertEqual(c["published_changes"], 2)
        self.assertEqual(c["unchanged_alert_triplets"], 4)
        for trial in c["concrete"].values():
            self.assertEqual(set(trial["matches"].values()), {trial["inputs"]})


if __name__ == "__main__":
    unittest.main()
