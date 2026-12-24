"""Permanent, explicit examples and structural identities; no execution graph."""

import unittest

from conditional377 import P, V, answers, as_edges, bits, closure, representatives


def evaluate(t, *edges):
    return answers(closure(V, set(edges)), t)


class Conditions(unittest.TestCase):
    # Values are mask, possible failure, possible no receipt, receipt on success/failure.
    def test_failure_and_save_need_the_same_run(self):
        x = evaluate(14, (0, P))
        self.assertEqual(x["DDDDD"], (1, 1, 1, 1, 0))
        self.assertEqual(x["AAAAD"], x["DDDDD"])
        self.assertEqual(x["DDDDA"], (3, 1, 0, 1, 1))
        self.assertEqual(x["DDDDF"], (2, 1, 1, 0, 1))

    def test_two_competitors_may_never_meet(self):
        x = evaluate(6, (0, P), (2, 3), (3, 1))
        self.assertEqual(x["DDDDF"], (0, 1, 1, 0, 0))
        self.assertEqual(x["AAAAF"], (2, 1, 1, 0, 1))
        self.assertEqual(x["DDDDD"], (2, 1, 0, 0, 1))

    def test_direct_needs_and_ancestors(self):
        x = evaluate(14, (0, 2), (2, P))
        self.assertEqual(x["DDDDD"], (1, 1, 1, 1, 0))
        self.assertEqual(x["AAAAD"], (3, 1, 0, 1, 1))
        self.assertEqual(x["AAAAF"], (2, 1, 1, 0, 1))

    def test_explicit_redundant_need_changes_publication(self):
        graph = closure(V, {(0, 2), (2, P)})
        self.assertEqual(graph, closure(V, {(0, 2), (2, P), (0, P)}))
        # The single unhandled loss is job 0 losing to 1. If 0 becomes a
        # direct predecessor of P, publication requires satisfying this edge.
        obligations = {(0, 1)}
        h = closure(V, graph | obligations)
        self.assertEqual(bits(graph, h, obligations), 3)
        self.assertEqual(bits(h, h, obligations), 1)

    def test_skipped_publication_blocks_the_first_failure(self):
        x = evaluate(12, (P, 0))
        self.assertEqual(x["DDDDF"], (0, 0, 1, 0, 0))
        self.assertEqual(x["AAAAF"], (0, 1, 1, 0, 0))

    def test_no_publication_when_failure_is_inevitable(self):
        x = evaluate(14, (1, 0), (0, P))
        self.assertEqual(x["DDDDD"], (0, 1, 1, 0, 0))
        self.assertEqual(x["DDDDF"], (2, 1, 0, 0, 1))

    def test_independent_race_can_remain_open(self):
        self.assertEqual(evaluate(14)["DDDDD"], (7, 1, 0, 1, 1))

    def test_invariants(self):
        count = 0
        for rel, t in representatives():
            count += 1
            a = answers(as_edges(rel), t)
            always = a["AAAAA"]
            self.assertEqual(always, a["DDDDA"])
            for tag in ("AAAAD", "DDDDD"):
                self.assertEqual(a[tag][0] & 5, always[0] & 5)
                self.assertLessEqual(a[tag][4], always[4])
            self.assertEqual(a["DDDDD"][2], a["DDDDF"][4])
            self.assertEqual(bool(a["DDDDD"][0]), bool(a["DDDDF"][2]))
            for tag in ("AAAAF", "DDDDF"):
                self.assertIn(a[tag][0], (0, 2))
        self.assertEqual(count, 8960)


if __name__ == "__main__":
    unittest.main()
