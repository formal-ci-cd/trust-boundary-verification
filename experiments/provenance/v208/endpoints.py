"""Enumerate every completion after a particular ordinary upload has finished.
No model, compiler, solver or previous verdicts are read.
"""

import sys
from itertools import permutations, product
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v193"))
from reference import encode, files, require, save, sha


def histories(tail, split, fixed):
    # Actor 0 has successfully created a parcel, other jobs have not attempted upload.
    actors = range(1, len(tail) + 1)
    overwrites = [i for i in actors if tail[i - 1] in "RK"]
    events = [(i, "create") for i in actors]
    if split:
        events.extend((i, "delete") for i in overwrites)
    states = {}
    for order in permutations(events):
        if split and any(
            order.index((i, "delete")) > order.index((i, "create")) for i in overwrites
        ):
            continue
        for success in product(
            (True,) if fixed else (False, True), repeat=len(overwrites)
        ):
            owner = 0
            failed = False
            choices = dict(zip(overwrites, success, strict=True))
            for i, op in order:
                if i in choices and (op == "delete" or not split) and choices[i]:
                    owner = None
                if op == "create":
                    if owner is None:
                        owner = i
                    elif tail[i - 1] in "NR":
                        failed = True
            require(owner is not None, "terminal store")
            states.setdefault((owner, failed), (order, success))
    return states


def properties(outcomes, n, gate):
    delivered = {
        i if gate == "all" or (gate == "failure") == fail else None
        for i, fail in outcomes
    }
    initial = 0 in delivered
    other = bool(delivered - {0, None})
    any_hit = initial or other
    empty = None in delivered
    return {
        "at": True,
        "finish": True,
        "vacant": False,
        "all_at_end": True,
        "no_completion": False,
        "multiple": False,
        "initial": initial,
        "other": other,
        "empty": empty,
        "mixed": any_hit and empty,
        "either": initial and other,
        "all_three": initial and other and empty,
        "forced": any_hit and not empty,
        "blocked": not any_hit,
        "still_mixed": False,
        "still_either": False,
        **{f"origin{i}": i in delivered for i in range(n)},
    }


def registry():
    rows = {}
    for length in (1, 2, 3):
        for tail in map("".join, product("NCRK", repeat=length)):
            data = {
                mode + str(int(fixed)): histories(tail, mode == "two", fixed)
                for mode, fixed in product(("one", "two"), (False, True))
            }
            for gate in ("success", "failure", "all"):
                ops = "N" + tail
                expected = {k: properties(x, len(ops), gate) for k, x in data.items()}
                rows[ops + "-" + gate] = {
                    "expected": expected,
                    "inputs": {n: sha(blob) for n, blob in files(ops, gate).items()},
                }
    require(len(rows) == 252, "population")
    return rows


if __name__ == "__main__":
    data = registry()
    print(len(data), sha(encode(data)))
    for prop in ("initial", "other", "empty", "mixed", "either", "all_three"):
        print(
            prop,
            [
                sum(r["expected"][k][prop] for r in data.values())
                for k in ("one0", "two0", "one1", "two1")
            ],
        )
    if len(sys.argv) > 1:
        save(Path(sys.argv[1]), data)
