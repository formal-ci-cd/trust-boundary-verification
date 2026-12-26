"""Small synthetic controls. All expected masks below are specified by hand."""

import unittest

from forecast504 import forecasts, predict
from inputs468 import at, graph_mask

CHAIN = graph_mask([("a", "b"), ("b", "c"), ("c", "d")])


def result(modes, split="1", fixed="1", allow="0", reader="SFrw", dag=0):
    bits = predict(dag, modes, split, fixed, allow, reader)
    if len(bits) != 128 or not set(bits) <= {"0", "1"}:
        raise ValueError("invalid vector")
    # For each generation, transpose the 8 mask rows of four counts.
    out = {}
    for i, job in enumerate("abcd"):
        part = bits[32*i:32*i+32]
        out[job] = [{m for m, present in enumerate(part[count::4]) if present == "1"}
                    for count in range(4)]
    return out


def by_job(ac, bd):
    return {"a": ac, "b": bd, "c": ac, "d": bd}


def zero_only(*masks):
    return [set(masks), set(), set(), set()]


class PrefixTests(unittest.TestCase):
    def test_no_replacements(self):
        for split in "01":
            for allow in "01":
                self.assertEqual(result("NNNN", split, allow=allow),
                                 by_job(zero_only(1), zero_only(1, 2)))
                self.assertEqual(result("NNNN", split, "0", allow),
                                 by_job(zero_only(5), zero_only(5, 6)))
                self.assertEqual(result("NNNN", split, "0", allow, "AFrw"),
                                 by_job(zero_only(7), zero_only(6, 7)))

    def test_atomic_and_split(self):
        self.assertEqual(result("NNNR", "0"),
                         {"a": zero_only(5), "b": zero_only(5, 6),
                          "c": zero_only(5), "d": zero_only(1, 2)})
        self.assertEqual(result("NNNR"),
                         {"a": [{5}, {1}, set(), set()], "b": [{5, 6}, {1, 2}, set(), set()],
                          "c": [{5}, {1}, set(), set()], "d": zero_only(1, 2)})
        self.assertEqual(list(forecasts(20, 21)), [(20, predict(*at(20)))])
        self.assertEqual(predict(*at(20))[:32], "0000"*5 + "1000" + "0000"*2)
        self.assertEqual(predict(*at(28))[:32], "00000100" + "0000"*3 + "1000" + "0000"*2)

    def test_three_others_can_wait(self):
        self.assertEqual(result("RRRR"), by_job(
            [{1, 2, 5}, {1, 5}, {1, 5}, {1}],
            [{1, 2, 5, 6}, {1, 2, 5, 6}, {1, 2, 5, 6}, {1, 2}]))

    def test_no_interleaving_in_chain(self):
        expected = {"a": zero_only(5), "b": zero_only(5, 6),
                    "c": zero_only(5), "d": zero_only(2)}
        for split in "01":
            self.assertEqual(result("NRRR", split, dag=CHAIN), expected)

    def test_reachable_deletion_after_tolerated_collision(self):
        self.assertEqual(result("NNRN", dag=CHAIN),
                         {"a": zero_only(1), "b": zero_only(),
                          "c": zero_only(), "d": zero_only()})
        self.assertEqual(result("NNRN", allow="1", dag=CHAIN),
                         {"a": zero_only(5), "b": zero_only(),
                          "c": zero_only(2), "d": zero_only()})

    def test_echo_can_fail_only_before_preparation(self):
        # With c successful and a newly saved, both waiting b,d are past echo.
        # Their collisions are tolerated. If either echo is still ahead it can fail.
        ca = graph_mask([("c", "a")])
        self.assertEqual(result("RRNR", fixed="0", allow="1", dag=ca)["a"],
                         [{5, 6, 7}, {5, 6, 7}, {6}, set()])


if __name__ == "__main__":
    unittest.main()
