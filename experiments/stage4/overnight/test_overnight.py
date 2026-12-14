"""Local tests of scoring assumptions. No solver or network required."""
import unittest
import automatic
import state_bounds
import expanded
import post
import oracle
import cache_controls
from boundary import decode
from sensitivity import registry

TOY = """MODULE main
CONSTANTS one, two;
FROZENVAR
  event_r0 : {push, pr};
  version_a : {one, two};
  version_b : {one, two};
VAR
  object_3 : boolean;
  object_3_armed : boolean;
  pc_j4 : {waiting, s1, post0, post1, done, failed, cancelled, skipped};
  cache_source_j7_s1 : 0..4;
INIT event_r0 = push
INIT version_a != version_b
INIT object_3 = FALSE
ASSIGN
  next(object_3) := case
    pc_j4 = post0 : TRUE;
    TRUE : object_3;
  esac;
DEFINE
  q := cache_source_j7_s1 = 4;
"""
EXPR = {"q":"cache_source_j7_s1 = 4"}


class Invariants(unittest.TestCase):
    def test_additions_keep_the_whole_query_and_no_new_constraints(self):
        for generate in (automatic.extend, expanded.extend, post.extend):
            extra, idx, _ = generate(TOY,EXPR)
            self.assertTrue(extra.startswith("\nDEFINE\n  auto_frozen := "))
            self.assertEqual(len(extra.splitlines()),len(idx)+3)
            self.assertGreater(len(idx),0)
            for name, row in idx.items():
                result = row["query"]
                if row["extra"] is not None:
                    result += " | !auto_frozen"
                if row["extra"]:
                    result += " | (" + row["extra"] + ")"
                self.assertIn(f"\n  {name} := {result};\n", extra)

    def test_inline_enum_is_not_a_mutable_initial_fact(self):
        first = automatic.frozen(TOY)
        later = expanded.facts(TOY)
        self.assertEqual(first,["(version_a != version_b)"])
        self.assertEqual(later, first+["(event_r0 = push)"])

    def test_post_order_uses_actual_source_and_permits_later_hooks(self):
        _, claims, _ = post.extend(TOY,EXPR)
        by_type = {v["family"]:v["extra"] for v in claims.values()}
        self.assertIn("pc_j4 = post0 | object_3 | cache_source_j7_s1 = 4",by_type["post_disabled"])
        self.assertIn("pc_j4 in {post1, done, failed, cancelled}",by_type["post_order"])

    def test_reject_mismatched_query_and_non_safety_modules(self):
        for generate in (automatic.extend,expanded.extend,post.extend):
            with self.assertRaises(ValueError):
                generate(TOY,{"q":"cache_source_j7_s1 = 1"})
        for generate in (automatic.extend,expanded.extend):
            with self.assertRaises(ValueError):
                generate(TOY+"FAIRNESS TRUE\n",EXPR)

    def test_frozen_values_count_but_transition_inputs_do_not(self):
        tiny = """MODULE main
FROZENVAR
  fixed : {one, two, three};
IVAR
  actor : 0..15;
VAR
  flag : boolean;
  singleton : {a};
INIT fixed = one
"""
        result = state_bounds.cardinality(tiny.splitlines())
        self.assertEqual(result["state_upper"],"6")
        self.assertEqual(result["input_combinations"],"16")
        self.assertEqual(result["bits_sum"],3)
        with self.assertRaises(ValueError):
            state_bounds.cardinality(tiny.replace("boolean","integer").splitlines())

    def test_target_queries_not_relabelled_after_observation(self):
        self.assertEqual(len(registry()),16)
        self.assertEqual(len(oracle.plan()),1728)
        self.assertEqual(len(cache_controls.plan()),128)

    def test_prior_effects_survive_failure_and_copies_are_indirect(self):
        self.assertEqual(oracle.step(["copy1","copy0","fail"],False),(False,[1,1]))
        self.assertEqual(oracle.step(["ifempty0","copy0","put0"],False),(False,[2,None]))
        self.assertEqual(oracle.step(["ok","remove0","put0"],True),(True,[2,2]))

    def test_unresolved_and_incomplete_logs_are_not_negative(self):
        text = ("SEED\n-- invariant FALSE is false\n-> State: 1.1 <-\nPICKED\nLEFT_q\n"
                "-- no proof or counterexample found with bound 4\nRIGHT_q\nCOMPLETE\n")
        self.assertEqual(decode(text,["q"],4),{"q":None})
        for damaged in (text.replace("COMPLETE",""),text.replace("bound 4","bound 2"),
                        text.replace("RIGHT_q","RIGHT_x"),text+"TYPE ERROR\n"):
            self.assertIsNone(decode(damaged,["q"],4))


if __name__ == "__main__":
    unittest.main()
