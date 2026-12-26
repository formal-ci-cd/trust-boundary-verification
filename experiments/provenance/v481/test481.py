"""Small checks with hand-derived receiver outcomes and entry classes."""

from itertools import product

from forecast481 import forecasts, predict, receives
from inputs481 import PILOT_IDS, TOTAL, at, index, inputs, key


def need(ok, label):
    if not ok:
        raise ValueError(label)


def test():
    need(TOTAL == 1440 and len(PILOT_IDS) == len(set(PILOT_IDS)) == 90, "cohort")
    need({(at(i)[0], at(i)[3], at(i)[4], at(i)[7]) for i in PILOT_IDS}
         == set(product("IAB", "SFA", "DAFKX", "01")), "strata")
    for i in (*PILOT_IDS, 0, TOTAL - 1):
        need(index(*at(i)) == i, i)
    need(len({key(*at(i)) for i in range(TOTAL)}) == TOTAL, "unique keys")

    # Every sender step succeeds. receive0 skips, so failure() must not match.
    m, alternate = "00001000", "01100000"
    for dep in "DAFKX":
        b = predict("B", "1", "u", "F", dep, "ab", "rw", "0")
        on = dep in "AK"
        want = ("111" if on else "000") + 2 * m + "00" + 2 * (alternate if on else m) + "00"
        need(b == want, dep)

    # a absent after failed send. A tolerated failed download still did not restore a.
    neither, b_only = frozenset(), frozenset("b")
    for dep, allow, second_possible in (
        ("D", "0", False), ("D", "1", True), ("F", "0", True),
        ("F", "1", False), ("K", "0", False), ("A", "0", True),
    ):
        outcomes = receives("FS", "0", "A", dep, "ab", allow)
        need(outcomes == ({neither, b_only} if second_possible else {neither}), (dep, allow))

    # a then b. b may fail after the a save; at send completion this is already known.
    args = ("A", "0", "u", "F", "K", "ab", "wr", "0")
    expected = "111" + "00000100" + "00001100" + "00" + 2 * "00000010" + "00"
    need(predict(*args) == expected, "distinct checkpoints")
    i = index(*args)
    need(list(forecasts(i, i + 1)) == [(i, expected)], "range")
    files = inputs(*args)
    need(b"needs: [a]" in files["source.yml"] and
         b"always() && needs.receive0.result == 'skipped'" in files["reader.yml"], "fixture")
    for i in (0, 1, 123, 719, 1439):
        b = predict(*at(i))
        need(len(b) == 39 and set(b) <= {"0", "1"} and b[19:21] == b[37:] == "00", i)
    print("Input indices, 45 pilot pairs, skip, failure, tolerance and entry checks passed")


if __name__ == "__main__":
    test()
