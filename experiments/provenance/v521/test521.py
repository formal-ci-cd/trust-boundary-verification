"""Negative controls for early failure and absence-based filtering."""

import sys
import unittest
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v513"))
from cli513 import check_layout, layout_failed
from filter521 import EMPTY, combine, names, plain, refined, uncondition


class Validation(unittest.TestCase):
    def test_early_exit(self):
        for code, timed in ((1, False), (0, True)):
            r = {"exit": code, "timeout": timed}
            self.assertTrue(layout_failed(r, b"", b"", True, "layout"))
            check_layout(r, "layout")
            self.assertNotIn("layout", r)
            self.assertEqual(r["unknown"], "timeout" if timed else "exit")
            for bad in (
                {"positive": {}},
                {"layout": "a" * 64},
                {"exit": 0, "timeout": False},
            ):
                with self.assertRaises(ValueError):
                    check_layout({**r, **bad}, "layout")

    def test_no_silent_order_acceptance(self):
        digest = b"job_order_sha256: " + b"a" * 64 + b"\n"
        m = b"job_order_mode: dependency\n"
        for raw in (b"", m, digest, m + digest * 2):
            with self.assertRaises(ValueError):
                layout_failed({"exit": 0, "timeout": False}, raw, b"", True, "layout")
        row = {"exit": 1, "timeout": False}
        self.assertTrue(
            layout_failed(row, m + digest, b'{"status": "timeout"}', True, "layout")
        )
        self.assertEqual(row["unknown"], "timeout")
        self.assertEqual(row["layout"], "a" * 64)

    def test_history_binding(self):
        term = "((delivery_object_0_saved & history_1) & pending_b = 3)"
        self.assertEqual(uncondition(term, 1, 3), "delivery_object_0_saved")
        for expr, s, p in ((term, 0, 3), (term, 1, 2), (term * 2, 1, 3)):
            with self.assertRaises(ValueError):
                uncondition(expr, s, p)

    def test_all_unconditioned_profiles(self):
        k = 2
        for flags in product((False, True), repeat=9):
            first = {plain(i): flags[i] for i in range(8)} | {EMPTY: flags[8]}
            expanded = {n for n, _, _, m in names(k) if flags[m or 8]}
            self.assertEqual(set(refined(k, first)), expanded)
            probes = {n: i % 2 == 1 for i, n in enumerate(sorted(expanded))}
            out = combine(k, first, probes)
            self.assertEqual(len(out), 104)
            self.assertEqual(out[plain(0)], flags[0])
            for name, _, _, _ in names(k):
                self.assertIs(out[name], probes.get(name, False))

    def test_reject_missing_invented_or_mistyped_answer(self):
        a = {plain(i): False for i in range(8)} | {EMPTY: True}
        b = dict.fromkeys(refined(2, a), True)
        for c, d in (
            ({k: v for k, v in a.items() if k != EMPTY}, b),
            (a, {}),
            (a, {**b, "unknown": True}),
            (a, {**b, "joint_0_0_0": 1}),
            ({**a, EMPTY: 1}, b),
        ):
            with self.assertRaises(ValueError):
                combine(2, c, d)


if __name__ == "__main__":
    unittest.main()
