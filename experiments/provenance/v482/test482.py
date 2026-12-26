"""Small hand controls and input-wide invariants. No verification tools are invoked."""

import unittest
from itertools import product

from check482 import DOMAINS, SENT, points, predict, receipts

P = "00100000"
M = "00001000"
G_OR_P = "01100000"
GM = "00000100"
M_OR_GM = "00001100"


def generation(saved, sent):
    return saved + sent + "00"


class TestPredictions(unittest.TestCase):
    def test_after_skipping(self):
        for dep in ("D", "F", "X"):
            self.assertEqual(predict("I", "1", "u", "F", dep, "ab", "rw", "0"),
                             "000" + generation(M, M) * 2)
        for dep in ("A", "K"):
            self.assertEqual(predict("I", "1", "u", "F", dep, "ab", "rw", "0"),
                             "111" + generation(M, M) + generation(G_OR_P, G_OR_P))

    def test_token_is_not_a_continuation(self):
        before = predict("A", "1", "u", "S", "D", "ab", "rw", "0")
        fixed = predict("A", "1", "1", "S", "D", "ab", "rw", "0")
        self.assertEqual(before, "111" + generation(P, P) + generation(G_OR_P, G_OR_P))
        self.assertEqual(fixed, "110" + generation(P, P) * 2)

    def test_missing_first_download(self):
        # Only DF can reach a writer. The first download requests the absent b.
        for dep, allow in product("DF", "01"):
            active = (dep == "D") == (allow == "1")
            expect = ("111" + generation(GM, M_OR_GM) if active else "000" + generation(M, M))
            self.assertEqual(predict("A", "0", "1", "F", dep, "ba", "rw", allow),
                             expect + generation(M, M))

    def test_sender_order_changes_entry_point(self):
        for order, saved, sent in (("I", M_OR_GM, M_OR_GM), ("A", GM, M_OR_GM), ("B", M, M)):
            bits = predict(order, "0", "1", "F", "X", "ab", "wr", "0")
            self.assertEqual(bits[3:21], generation(saved, sent))
        self.assertEqual(len(points("I", 0, SENT["I"])[0]), 3)

    def test_four_receiver_subsets(self):
        self.assertEqual(receipts("DD", "0", "S", "A", "ab", "0"), set(product((False, True), repeat=2)))
        self.assertEqual(receipts("DF", "0", "A", "D", "ba", "0"), {(False, False)})

    def test_inventory(self):
        total = 0
        for args in product(*DOMAINS):
            bits = predict(*args)
            total += 1
            self.assertEqual(len(bits), 39)
            self.assertLessEqual(set(bits), {"0", "1"})
            self.assertGreaterEqual(bits[0], bits[1])
            self.assertGreaterEqual(bits[1], bits[2])
            if args[2] == "u":
                self.assertEqual(bits[1], bits[2])
            if args[4] in "AKX":
                self.assertEqual(bits, predict(*args[:-1], "1" if args[-1] == "0" else "0"))
            hits = []
            for start in (3, 21):
                saved, sent = [bits[i:i+8] for i in (start, start + 8)]
                self.assertEqual(saved[0] + sent[0] + bits[start+16:start+18], "0000")
                for segment in (saved, sent):
                    self.assertIn("1", segment)
                    self.assertEqual(segment[3] + segment[7], "00")
                    if args[1] == "0":
                        self.assertEqual(segment[1:4], "000")
                    else:
                        self.assertEqual(segment[5:], "000")
                hits.append(any(sent[i] == "1" for i in (1, 2, 5, 6)))
            self.assertEqual(bits[0] == "1", any(hits))
        self.assertEqual(total, 1440)

    def test_invalid_parameter(self):
        with self.assertRaises(ValueError):
            predict("I", "0", "u", "S", "", "ab", "rw", "0")


if __name__ == "__main__":
    unittest.main()
