"""Tests for new observer verification, including artificial observation faults."""

import copy
import unittest

from objects import join, project, questions
from trace_replay import inspect
from receipt import compare_base, decode, measure
from order_certificate import certify, source_factor, provenance


class Observers(unittest.TestCase):
    def test_renumber_only_the_auxiliary_inputs(self):
        sample = """MODULE main
IVAR
  cache_max_9 : 0..3;
  cache_max_10 : 0..3;
  actor : 0..2;
VAR
  dummy : boolean;
TRANS cache_max_9 >= cache_max_10
"""
        edited = sample.replace("cache_max_10", "cache_max_12").replace(
            "cache_max_9", "cache_max_11"
        )
        self.assertEqual(compare_base(edited, sample), "alpha")
        self.assertEqual(compare_base(sample, sample), "byte")
        for bad in (
            edited.replace(">=", "<="),
            edited.replace("actor", "other"),
            edited.replace("0..3", "0..4"),
            edited.replace("cache_max_11", "cache_max_12"),
        ):
            with self.assertRaises(ValueError):
                compare_base(bad, sample)

    def test_remove_only_observations(self):
        base = """VAR
  keep : boolean;
ASSIGN
  init(keep) := FALSE;
  next(keep) := keep;
"""
        added = (
            base.replace("VAR\n", "VAR\n  object_receipt_6 : boolean;\n")
            + """  init(object_receipt_6) := FALSE;
  next(object_receipt_6) := case
    keep : TRUE;
    TRUE : object_receipt_6;
  esac;
"""
        )
        self.assertEqual(project(added), base)
        self.assertNotEqual(project(added.replace(":= keep;", ":= object_receipt_6;")), base)

    def test_receipt_identity(self):
        m = dict(
            objects=[dict(id="object_0", job=0, step=1, post=False, cache=False)],
            variables={"object_0": {"initial": "FALSE"}, "outcome_j0_s1": {}},
            members=[dict(object="object_0", relative_path="x", presence="saved_x")],
            member_receipts=[dict(object="object_0", relative_path="x", received="r")],
        )
        src, origins, sites = measure(m, "MODULE main\n")
        self.assertEqual((origins, sites), (1, 1))
        self.assertIn("object_0 & saved_x & outcome_j0_s1 = ", src)
        self.assertIn("r & !v3_seen_0", src)
        for field, value in [("object", "object_1"), ("relative_path", "y")]:
            bad = copy.deepcopy(m)
            bad["member_receipts"][0][field] = value
            with self.assertRaises((KeyError, ValueError)):
                measure(bad, "MODULE main\n")
        m["member_receipts"] = []
        self.assertIsNone(measure(m, "MODULE main\n"))
        m["object_receipts"] = [dict(object="object_0", received="receipt")]
        whole, n = questions(m, "MODULE main\n")
        self.assertEqual(n, 1)
        self.assertIn("receipt & !v3_seen_object_0", whole)
        self.assertNotIn("saved_x", whole)

    def test_reject_wrong_query(self):
        sample = b"""INITCHECK
-- invariant FALSE   is false
-> State: 1.1 <-
SAVECHECK
-- invariant !v3_wrong_order   is true
LIVE
-- invariant !v3_received   is false
-> State: 2.1 <-
  v3_received = TRUE
COMPLETE
"""
        self.assertEqual(decode(sample, 0), dict(invariant="proved", existence="present"))
        wrong = sample.replace(b"v3_wrong_order", b"v3_inconsistent")
        self.assertEqual(decode(wrong, 0)["invariant"], "unknown")
        wrong = sample.replace(b"v3_received = TRUE", b"v3_created = TRUE")
        self.assertEqual(decode(wrong, 0)["existence"], "unknown")

    def test_source_is_required(self):
        self.assertTrue(source_factor("((a | b) & object_1)", "object_1"))
        self.assertTrue(source_factor("(a & object_1 & choice_j4_s3 = 2)", "object_1"))
        for expr in [
            "(a | b & object_1)",
            "(a -> b & object_1)",
            "(a & !object_1)",
            "(a & object_10)",
            "(a) | (a & object_1)",
            "(a & (b & object_1)",
        ]:
            self.assertFalse(source_factor(expr, "object_1"), expr)

    def test_certificate_rejects_broken_latches(self):
        m = dict(
            objects=[dict(id="object_0", job=0, step=1, post=False, cache=False)],
            variables={"object_0": {"initial": "FALSE"}, "outcome_j0_s1": {}},
            object_receipts=[dict(object="object_0", received="object_receipt_0")],
        )
        source = "MODULE main\nASSIGN\n"
        guard = "    (pc_j1 = s2 & object_0) : TRUE;\n"
        for name in ("transfer", "object_receipt_0"):
            source += (
                f"  init({name}) := FALSE;\n  next({name}) := case\n"
                + guard
                + f"    TRUE : {name};\n  esac;\n"
            )
        text, _ = questions(m, source)
        base = text.split("\nDEFINE\n  v3_not_inductive", 1)[0]
        self.assertEqual(certify(text, base, 1), (1, 1))
        for a, b in [
            (guard, guard * 2),
            (guard, ""),
            (" & object_0)", " | object_0)"),
            ("init(transfer) := FALSE", "init(transfer) := TRUE"),
            ("TRUE : object_receipt_0", "TRUE : FALSE"),
            ("!v3_seen_object_0", "v3_seen_object_0"),
            ("v3_received := object_receipt_0", "v3_received := !object_receipt_0"),
            ("v3_seen_object_0 |", "v3_seen_object_0 &"),
            ("transfer <->", "transfer ->"),
        ]:
            broken = text.replace(a, b, 1)
            self.assertNotEqual(broken, text)
            with self.assertRaises(ValueError, msg=a):
                certify(broken, base, 1)

    def test_provenance_binding(self):
        text = "(object_receipt_0 & !v3_seen_object_0)\n"
        for name in ("untrusted_transfer", "object_receipt_0", "object_receipt_0_untrusted"):
            guard = "(x & object_0)"
            if "untrusted" in name:
                guard = f"({guard} & object_0_untrusted)"
            text += (
                f"  init({name}) := FALSE;\n  next({name}) := case\n"
                f"    {guard} : TRUE;\n    TRUE : {name};\n  esac;\n"
            )
        self.assertEqual(provenance(text), 1)
        for old, new in [
            ("object_0_untrusted", "object_1_untrusted"),
            (" & object_0_untrusted", " | object_0_untrusted"),
            ("init(untrusted_transfer) := FALSE", "init(untrusted_transfer) := TRUE"),
        ]:
            with self.assertRaises(ValueError):
                provenance(text.replace(old, new))

    def test_same_transition_required(self):
        model = """  next(v3_seen_object_2) := v3_seen_object_2 | (object_2 & outcome_j1_s0 = v73756363657373);
  v3_wrong_order := (object_receipt_1 & !v3_seen_object_2);
"""
        data = b"""LIVE
-- invariant !v3_received   is false
  -> State: 2.1 <-
    object_receipt_1 = FALSE
    object_receipt_1_untrusted = FALSE
    v3_received = FALSE
    object_2 = TRUE
    outcome_j1_s0 = v73756363657373
    object_2_untrusted = TRUE
  -> State: 2.2 <-
    v3_seen_object_2 = TRUE
    v3_received = TRUE
    object_receipt_1 = TRUE
    object_receipt_1_untrusted = TRUE
    object_2 = FALSE
    object_2_untrusted = FALSE
COMPLETE
"""
        self.assertEqual(inspect(model, data), (1, 1))
        for old, new in [
            (b"object_2 = TRUE", b"object_2 = FALSE"),
            (b"v73756363657373", b"skipped"),
            (b"2.2", b"2.3"),
            (b"object_receipt_1_untrusted = TRUE", b"object_receipt_1_untrusted = FALSE"),
        ]:
            with self.assertRaises(ValueError):
                inspect(model, data.replace(old, new))

    def test_join(self):
        for size in [1, 2, 3, 10001]:
            terms = ["flag_" + str(i) for i in range(size)]
            formula = join(terms)
            self.assertEqual(formula.replace("(", "").replace(")", "").split(" | "), terms)
        with self.assertRaises(ValueError):
            join([])


if __name__ == "__main__":
    unittest.main()
