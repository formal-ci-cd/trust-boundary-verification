"""Small controls only. Read the graph as given edges and replay whole orders."""

import unittest
from collections import defaultdict
from itertools import permutations, product

from reference376 import expected

# These are hand-chosen self-checks of the oracle, not an evaluation panel.
COVERS = (
    (),
    ((1, 4),),
    ((0, 1), (1, 2), (2, 4)),
    ((0, 2), (1, 2), (2, 3), (1, 4), (0, 4)),
    ((4, 2), (2, 0), (4, 3), (3, 1)),
    ((0, 1), (4, 2), (2, 3), (1, 3)),
)


def layout(edges):
    orders = [
        s
        for s in permutations(range(5))
        if all(s.index(a) < s.index(b) for a, b in edges)
    ]
    prior = [[a for a, b in edges if b == i] for i in range(5)]
    # x is below y iff x precedes y in every linearization.
    relation = sum(
        1 << (5 * a + b)
        for a, b in permutations(range(5), 2)
        if all(s.index(a) < s.index(b) for s in orders)
    )
    return orders, prior, relation


def replay(orders, prior, flags, t):
    first = defaultdict(set)
    saved = defaultdict(set)
    finals = defaultdict(set)
    no_target = False
    kinds = [set() for _ in range(5)]
    for seq in orders:
        objects = set()
        result = {}
        bad = set()
        for i in seq:
            if any(j in bad for j in prior[i]):
                bad.add(i)
            allow = {
                "F": i in bad,
                "D": all(result[j] == "done" for j in prior[i]),
                "A": True,
            }
            name = ("before", "before", "after", "after", "report")[i]
            if not allow[flags[i]]:
                result[i] = "skipped"
            elif name not in objects:
                objects.add(name)
                result[i] = "done"
            elif t & (1 << i):
                result[i] = "done"
            else:
                bad.add(i)
                result[i] = "failed"
            kinds[i].add(result[i])
        if "report" not in objects:
            no_target = True
            continue
        gain = "failed" in result.values()
        pos = seq.index(4) + 1
        first[seq[:pos]].add(gain)
        for stop in range(pos, 6):
            saved[seq[:stop]].add(gain)
        finals[seq].add(gain)

    gains = set().union(*finals.values())
    out = {
        "no_pr_object_available": bool(first),
        "no_pr_object_restored": bool(finals),
        "no_pr_artifact_boundary": True in gains,
        "to_failure": True in gains,
        "to_success": False in gains,
        "joint": False,
        "terminal_without_receipt": no_target,
    }
    for stage, all_states, enter in [("saved", saved, first), ("sent", finals, finals)]:
        root = "no_boundary_outcome_" + stage
        out[root] = bool(all_states)
        out[root + "_yes"] = True in gains
        out[root + "_no"] = False in gains
        out[root + "_may_block"] = False
        out[root + "_may_diverge"] = bool(all_states)
        for middle, mapping in [("", all_states), ("_entry", enter)]:
            for suffix, goal in [
                ("_branch", {True, False}),
                ("_only_yes", {True}),
                ("_only_no", {False}),
                ("_stuck", set()),
            ]:
                out[root + middle + suffix] = goal in mapping.values()
    for j, options in enumerate(kinds):
        for end in ("done", "skipped", "failed"):
            out[f"j{j}_{end}"] = end in options
    return out


class Checks(unittest.TestCase):
    def test_all_always_and_reversed_writes(self):
        self.assertTrue(
            expected("0000000-0-AAAAA")["no_boundary_outcome_saved_entry_only_yes"]
        )
        self.assertTrue(
            expected("0000000-f-AAAAA")["no_boundary_outcome_saved_entry_only_no"]
        )
        row = expected("0000000-5-AAAAA")
        self.assertTrue(row["no_boundary_outcome_saved_entry_branch"])
        self.assertFalse(row["no_boundary_outcome_sent_entry_branch"])

    def test_absence_has_no_checkpoint(self):
        row = expected("0000000-0-FFFFF")
        self.assertEqual(
            {k for k, x in row.items() if x},
            {"terminal_without_receipt", *(f"j{i}_skipped" for i in range(5))},
        )

    def test_optional_report_does_not_add_a_read_side_receipt(self):
        row = expected("0000200-0-AAFFD")
        for k in (
            "j4_skipped",
            "j4_done",
            "terminal_without_receipt",
            "to_failure",
            "no_pr_object_restored",
        ):
            self.assertTrue(row[k], k)
        for k in (
            "to_success",
            "no_boundary_outcome_saved_no",
            "no_boundary_outcome_saved_entry_branch",
            "joint",
        ):
            self.assertFalse(row[k], k)

    def test_skip_vs_failure_and_ancestry(self):
        x = expected("0004296-0-AADFF")
        self.assertTrue(x["j2_skipped"] and x["j4_done"])
        y = expected("0004296-0-AAFFD")
        self.assertTrue(y["j1_failed"] and y["j2_done"] and y["j4_done"])
        z = expected("0004296-2-AAFFD")
        self.assertTrue(z["j1_done"] and z["j2_skipped"] and z["j4_skipped"])
        self.assertFalse(z["j1_failed"])

    def test_malformed(self):
        for key in (
            None,
            "0-0-AAAAA",
            "0000000-10-AAAAA",
            "0000000-0-DAFXF",
            "0000000-0-AAAAA\n",
            "2000000-0-AAAAA",
            "0000001-0-AAAAA",
            "0000022-0-AAAAA",
            "0000082-0-AAAAA",
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                expected(key)

    def test_replay(self):
        for edges in COVERS:
            orders, prior, c = layout(edges)
            for flags in map("".join, product("ADF", repeat=5)):
                for t in (0, 5, 10, 15):
                    key = f"{c:07x}-{t:x}-{flags}"
                    actual = expected(key)
                    self.assertEqual(len(actual), 48)
                    self.assertTrue(all(type(v) is bool for v in actual.values()))
                    self.assertEqual(actual, replay(orders, prior, flags, t), key)


if __name__ == "__main__":
    unittest.main()
