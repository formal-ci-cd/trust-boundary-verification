"""Recompute counts and the two YAML-level contrasts."""

import sys
from collections import Counter
from pathlib import Path

from trial340 import FIRST, check, dump, read, registry, require

if __name__ == "__main__":
    if len(sys.argv) == 4:
        first, remaining, dest = [Path(x) for x in sys.argv[1:]]
        data = read(first.read_bytes())
        rest = read(remaining.read_bytes())
        a, b = data["rows"].keys(), rest["rows"].keys()
        require(a == FIRST and not a & b, "disjoint")
        for obj in [data, rest]:
            check(obj, {k: v for k, v in registry().items() if k in obj["rows"]})
        data["rows"].update(rest["rows"])
        check(data, registry())
        dump(dest, data)
    else:
        data = read(Path(__file__).with_name("results.json").read_bytes())
    check(data, registry())
    out = {k: r["observation"]["answers"] for k, r in data["rows"].items()}
    defs = ["no_boundary_outcome_saved_" + n for n in ("yes", "no", "entry_branch")]
    counts = Counter(tuple(a[x] for x in defs) for a in out.values())
    require(
        counts == {(0, 1, 0): 24, (1, 0, 0): 24, (1, 1, 1): 12, (1, 1, 0): 4}, "totals"
    )
    print(counts)
    for strict in ("01", "10"):
        for rights in ("01", "10"):
            a, b = out[strict + "11" + rights], out["11" + strict + rights]
            diff = {n for n in a if a[n] != b[n]}
            require(
                diff
                == {
                    "no_boundary_outcome_saved" + t
                    for t in (
                        "_entry_branch",
                        "_branch",
                        "_entry_only_yes",
                        "_entry_only_no",
                    )
                },
                "paired difference",
            )
            print(strict, rights, len(diff))
