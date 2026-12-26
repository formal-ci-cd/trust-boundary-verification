"""Find surviving generations by matching successful replacements to distinct deletion events."""

import json
import sys
from functools import lru_cache, reduce
from itertools import combinations, permutations, product
from operator import or_
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v468"))
import inputs468 as source

JOBS = "abcd"
PIN = "c97322ada3835ce35b920f4dae87189a3a37eb0a21db35257a8785fff20a208a"


def assignments(needs, order, fixed, allow):
    # C: created, X: attempted but failed, E: preparation failed, -: skipped.
    for choices in product("CX" if fixed else "CXE", repeat=4):
        done = set()
        actions = []
        for i in order:
            if not needs[i] <= done:
                if choices[i] != "C":  # The unused choice has one canonical value.
                    break
                actions.append("-")
                continue
            act = choices[i]
            actions.append(act)
            if act == "C" or (act == "X" and allow and JOBS[i] in "bd"):
                done.add(i)
        else:
            if "C" in actions and (not fixed or actions[0] == "C"):
                yield len(done) == 4, actions


@lru_cache(maxsize=8)
def requirements(dag, split, fixed, allow):
    needs = [set() for _ in JOBS]
    for n, (a, b) in enumerate(source.EDGES):
        if dag & (1 << n):
            needs[JOBS.index(b)].add(JOBS.index(a))
    results = set()
    for order in permutations(range(4)):
        release = [max((order.index(p) + 1 for p in needs[i]), default=0) for i in order]
        if any(start > n for n, start in enumerate(release)):
            continue
        for success, actions in assignments(needs, order, fixed, allow):
            creates = [n for n, a in enumerate(actions) if a == "C"]
            required = []
            for p, q in zip(creates, creates[1:]):
                # A fixed-success failure between p and q must collide with a live object.
                first = q if fixed else p + 1
                donors = 0
                for t, job in enumerate(order):
                    start = release[t] if split else t
                    if actions[t] in "CX" and first <= t and start <= q:
                        donors |= 1 << job
                required.append(donors)
            results.add((int(not success), order[creates[-1]], tuple(sorted(required))))
    return results


def feasible(required, replace):
    # Hall's condition on at most three intervals, with one deletion per overwriting job.
    for n in range(1, len(required) + 1):
        for subset in combinations(required, n):
            if (reduce(or_, subset) & replace).bit_count() < n:
                return False
    return True


def survivors(dag, modes, split, fixed, allow):
    replace = sum(1 << i for i, mode in enumerate(modes) if mode == "R")
    live = [0, 0]  # success, failure
    for status, job, required in requirements(dag, split == "1", fixed == "1", allow == "1"):
        if not live[status] & (1 << job) and feasible(required, replace):
            live[status] |= 1 << job
    return tuple(live)


def classify(success, failure):
    result = {}
    for reader, writable in (("SFrw", failure), ("SFwr", success)):
        for token, mask in (("u", 0b1111), ("1", 0b0101)):
            bits = (success | failure, writable, writable & mask)
            result[reader + "-" + token] = "".join("1" if bit else "0" for bit in bits)
    return result


def snapshot():
    if source.sha(Path(source.__file__).read_bytes()) != PIN:
        raise ValueError("input definition changed")
    return {i: classify(*survivors(*spec[:-1]))
            for i, spec in enumerate(source.settings()) if spec[-1] == "SFrw"}


def selftest():
    def graph(*arcs):
        return source.graph_mask(tuple(pair) for pair in arcs)

    # All first arrivals possible, every sender run fails.
    assert survivors(0, "NNNN", "0", "1", "0") == (0, 15)
    assert survivors(0, "NNNN", "1", "1", "1") == (0, 15)
    line = graph("ab", "bc", "cd")
    assert survivors(line, "RRRR", "0", "1", "0") == (8, 7)
    assert survivors(line, "NNRN", "0", "1", "0") == (0, 1)
    assert survivors(line, "NNRN", "0", "1", "1") == (4, 1)
    # A deletion by d between b and a permits a to survive. It cannot also clear a for c.
    fork = graph("ba", "bd", "ac")
    atomic = survivors(fork, "NNNR", "0", "1", "0")
    split = survivors(fork, "NNNR", "1", "1", "0")
    assert (atomic, split) == ((0, 10), (0, 11))
    assert survivors(fork, "NNNR", "0", "0", "0") == (0, 11)
    assert classify(*atomic) == {"SFrw-u": "111", "SFrw-1": "110", "SFwr-u": "100", "SFwr-1": "100"}
    assert classify(*split)["SFrw-1"] == "111"
    assert not feasible((8, 8), 8) and feasible((9, 8), 9)
    print("8 sender cases plus permission and matching controls passed")


if __name__ == "__main__":
    if not __debug__:
        raise ValueError("run without -O")
    if sys.argv[1:] == ["--check"]:
        selftest()
    elif len(sys.argv) == 1:
        results = snapshot()
        assert len(results) == 69504
        json.dump(results, sys.stdout, separators=(",", ":"))
        print()
    else:
        raise SystemExit("usage: last472.py [--check]")
