"""Bind the observed selector, save and download to the chosen upstream."""

import sys
from collections import Counter
from pathlib import Path

from multi253 import PIN, encode, plan, read, require, sha


def score(path):
    raw = read(path.read_bytes())
    ref = plan()
    rows = raw["rows"]
    require(
        raw["pin"] == PIN == sha(encode(ref)) and ref.keys() == rows.keys(), "registry"
    )
    n = Counter()
    for k, r in rows.items():
        a = r["observed"]
        require("unknown" not in r and a == ref[k]["expected"], k)
        _, _, _, _, selected, _, reverse = ref[k]["args"]
        j = selected ^ int(reverse)
        require(r["from"] == j, k)
        require(
            set(r["traces"]) == {t for t in ("restore", "opposite_delivered") if a[t]},
            k,
        )
        for name, (u, s, e, slot) in r["traces"].items():
            require(
                u == (j if name == "restore" else 1 - j)
                and slot == u + 1
                and 0 < s < e,
                k,
            )
        if reverse:
            first = rows[f"M{int(k[1:]) - 1:03}"]
            require(a == first["observed"] and j != first["from"], k)
            n["permutations"] += 1
        n.update(a)
        n["both_somewhere"] += a["restore"] and a["no"]
        n["unscoped_only"] += a["any"] and not a["restore"]
    return n


if __name__ == "__main__":
    base = score(Path(__file__).with_name("results.json"))
    for s in sys.argv[1:]:
        require(score(Path(s)) == base, s)
    print(dict(base))
