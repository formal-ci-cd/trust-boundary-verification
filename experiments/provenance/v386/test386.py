"""Counterexamples and data-integrity tests, using only the saved archives."""

import unittest

from audit386 import ALL, JOB_LABELS, SCOPES, decode, load, read, validate_record
from predict386 import P, V, closure, cyclic, failed_sets, parents, terminals


def endpoint_test(graph, t, rule):
    g = closure(V, graph)
    direct, anc = parents(g)
    return terminals(
        g, t, rule, sorted(V, key=lambda j: len(anc[j])), direct, anc, failed_sets(t)
    )


class Record(unittest.TestCase):
    def test_duplicate_keys(self):
        with self.assertRaises(ValueError):
            read(b'{"rows":{},"rows":{}}')

    def test_invalid_observation(self):
        key = "0000000-0-AAAAA"
        row = ["0" * 48, *(["1" * 64] * 4), 1.1, 2, "2" * 64]
        validate_record(key, row)
        for index, wrong in (
            (0, "0" * 47),
            (0, "0" * 47 + "?"),
            (1, "z" * 64),
            (5, float("nan")),
            (6, False),
        ):
            bad = row.copy()
            bad[index] = wrong
            with self.assertRaises(ValueError):
                validate_record(key, bad)

    def test_bit_polarity(self):
        for entry, mask in (("only_yes", 2), ("only_no", 1), ("branch", 4)):
            truth = "".join(
                str(int(n == "no_boundary_outcome_saved_entry_" + entry)) for n in ALL
            )
            self.assertEqual(decode(truth)[0][0], mask)

    def test_global_order_can_forbid_individually_possible_winners(self):
        # Hard 0 and 3 each must win. The edges 0->1 and 3->2 close a cycle.
        g = {(1, 3), (2, 0)}
        self.assertTrue(cyclic(g | {(0, 1), (3, 2)}))
        _, ends = endpoint_test(g, 6, "AAAAA")
        self.assertEqual(ends, {(True, True)})


class Observed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = [load(scope) for scope in SCOPES]

    def same_key(self, k):
        return [decode(r[k][0]) for r in self.rows]

    def test_one_dependency_separates_two_branch_questions_only(self):
        before = {(0, 2)}
        after = before | {(0, P)}
        for mode in ("AAAAA", "AAAAD", "DDDDA", "DDDDD"):
            self.assertEqual(
                endpoint_test(before, 13, mode), endpoint_test(after, 13, mode)
            )
            for data in self.rows:
                x, p = decode(data["0000004-d-" + mode][0])
                y, q = decode(data["0000014-d-" + mode][0])
                self.assertEqual((x[0], y[0]), (7, 3))
                self.assertEqual(
                    {n for n in ALL if p[n] != q[n]},
                    {
                        "no_boundary_outcome_saved_branch",
                        "no_boundary_outcome_saved_entry_branch",
                    },
                )

    def test_failure_receipt_changes_while_all_job_answers_match(self):
        (x, p), (y, q) = self.same_key("0004014-a-AAAAD")
        self.assertEqual((x, y), ((3, 1, 1, 1, 1), (1, 1, 1, 1, 0)))
        self.assertTrue(all(p[n] == q[n] for n in JOB_LABELS))

    def test_direct_parent_isnt_an_ancestor_scope(self):
        (x, _), (y, _) = self.same_key("0004014-e-AAAAD")
        self.assertEqual((x, y), ((3, 1, 0, 1, 1), (1, 1, 1, 1, 0)))

    def test_differences_after_publication(self):
        for mode, slot, old in (
            ("DDDDA", "j0_skipped", False),
            ("DDDDF", "j0_done", True),
        ):
            (x, p), (y, q) = self.same_key("0104400-b-" + mode)
            self.assertEqual(x, y)
            self.assertEqual({n for n in ALL if p[n] != q[n]}, {slot})
            self.assertEqual(p[slot], old)


if __name__ == "__main__":
    unittest.main()
