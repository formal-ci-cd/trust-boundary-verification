"""Independently classify correct pairs and both cross-pair directions."""

import sys
from collections import Counter
from itertools import product
from pathlib import Path

from pairs252 import plan, read, require


def score(path, old=False):
    ref = plan()
    rows = read(path.read_bytes())["rows"]
    n = Counter()
    for k, mode, tag in product(
        ("0101000", "1101000"),
        ("normal", "focus", "bdd"),
        ("index", "id", "mixed", "reverse"),
    ):
        key = f"{k}-{mode}-{tag}"
        obs = rows[key]
        same = tag in ("id", "index")
        truth = ref[k]["position" if tag in ("index", "mixed") else "intended"][1]
        require(obs["expected"] is (truth if same else None), key)
        if same or old:
            require(
                obs["exit"] == 0
                and obs["reachable"] is truth
                and obs["log_created"] is True,
                key,
            )
            n["intact" if same else "mixed_verdict"] += 1
        else:
            require(
                obs["exit"] != 0
                and obs["reachable"] is None
                and obs["log_created"] is False
                and "denied_artifact_route" in obs["diagnostic"],
                key,
            )
            n["mixed_rejected"] += 1
        require(obs["ok"] is (same or not old), key)
    require(len(rows) == sum(n.values()), "count")
    return n


if __name__ == "__main__":
    for rev in ("before", "after"):
        counts = score(Path(__file__).with_name(rev + ".json"), rev == "before")
        print(rev, dict(counts))
    for p in sys.argv[1:]:
        require(score(Path(p)) == counts, p)
