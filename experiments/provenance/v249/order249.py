"""Nested witnesses: track one live episode instead of joining two event sets."""

import sys
from collections import Counter
from itertools import product
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v247"))
from design247 import encode, histories, require, sha


def reference():
    rows = {}
    for modes in product(range(5), repeat=3):
        paths = list(histories(modes))
        key = "C-" + "".join(map(str, modes))
        cases = []
        for s, t in product("abc", ("report", "review")):
            stored = any(v == s for path, _, _ in paths for _, _, v in path)
            received = any(job == t and owner for _, job, owner in paths)
            joint = any(
                job == t and any(v == s for _, _, v in path) for path, job, _ in paths
            )
            true = any(job == t and owner == s for _, job, owner in paths)
            replaced = any(
                job == t and owner != s and any(v == s for _, _, v in path)
                for path, job, owner in paths
            )
            require(
                (not true or joint)
                and (not joint or (stored and received))
                and joint == (true or replaced),
                "partition",
            )
            cases.append(
                {
                    "separate": stored and received,
                    "ordered": joint,
                    "end": true,
                    "route": true,
                    "replaced": replaced,
                }
            )
        rows[key] = cases
    return rows


def count(ref):
    result = Counter()
    for cases in ref.values():
        for item in cases:
            result.update(item)
            result["different_paths"] += item["separate"] and not item["ordered"]
            result["later_replaced"] += item["ordered"] and not item["route"]
            result["both"] += item["route"] and item["replaced"]
    return dict(result)


if __name__ == "__main__":
    data = reference()
    print(sha(encode(data)), count(data))
