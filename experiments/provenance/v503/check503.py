"""Small hand-picked synthetic graphs only. No five-job enumeration or solver."""

import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v496"))
from check496 import graph, need, outcomes, profile


def replay(pred, modes, i, allow, fixed=True):
    need(2 <= len(modes) <= 4, "small cases only")
    atomic, split = [graph(pred, modes, fixed, allow, div, ("report",) * len(modes))
                     for div in (False, True)]
    table = defaultdict(set)
    for (pc, _), ends in split[0][i].items():
        table[pc.count("c")].add("".join(sorted(ends)))
    for k in (2, 3):
        need(table.get(k, set()) <= table.get(1, set()), (pred, modes, k))
    for t in (False, True):
        for reader in ("SFrw", "AFrw"):
            before = {outcomes(v, i, fixed, reader, t) for v in atomic[0][i].values()}
            after = {outcomes(v, i, fixed, reader, t) for v in split[0][i].values()}
            need(before <= after, (i, reader, t))
    return {
        "sender_by_pending": {str(k): sorted(v) for k, v in table.items()},
        "atomic": profile(atomic, i, fixed, "SFrw"),
        "split": profile(split, i, fixed, "SFrw"),
        "entries": {pc: "".join(sorted(ends)) for (pc, _), ends in split[0][i].items()},
    }


def examples():
    zero = replay(((3,), (), (1,), (1,)), "RNNR", 0, True)
    need(zero["sender_by_pending"] == {"0": ["F", "S"]}, "zero")
    need(zero["atomic"] == ["01000000", "01000000", "00"]
         and zero["split"] == ["01100000", "01100000", "11"], "distinct G and P")

    one = replay(((), (), ()), "NRR", 0, False)
    need(one["sender_by_pending"] == {"0": ["FX"], "1": ["F", "FX"], "2": ["F"]},
         "one necessary")
    need(one["atomic"][0] == "00000100" and one["split"][0] == "01000100", "one")

    child = replay(((), (), (), (0, 1)), "NRRR", 0, False)
    need(child["entries"]["Dcce"] == child["entries"]["DcDe"] == "F"
         and child["entries"]["DDce"] == "FX", "keep the blocking parent")
    # Three pending, mixed allowed failures, variable outcomes, and an earlier dependency.
    more = [
        replay(((), (), (), ()), "NRRR", 0, False),
        replay(((), (), (), ()), "NRRR", 0, True, False),
        replay(((), (), (), (0, 1)), "NRRR", 0, True),
        replay(((1,), (), (1,), (1,)), "RNRR", 0, False, False),
        replay(((1,), (), (1,), (1,)), "RNRR", 0, True, False),
    ]
    need("3" in more[0]["sender_by_pending"] and
         all("2" in row["sender_by_pending"] for row in more), "pending cases")
    return {"zero": zero, "one": one, "blocking_parent": child,
            "other_cases": [row["sender_by_pending"] for row in more]}


if __name__ == "__main__":
    print(json.dumps(examples(), sort_keys=True, indent=2))
