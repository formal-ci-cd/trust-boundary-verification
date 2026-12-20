"""Recheck pending observations independently of the other invariants."""

from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import sys
from receipt77 import read, emit, check_solver, cases, solve, require
from supplement import merge


def main(root, d, audit):
    check_solver()
    _, work = cases(root)
    prior = merge(d, work, ["sat", "backward", "short", "free", "induction"])
    require(all(read(d / "guards.json").values()), "transfer equivalence")

    def run(i):
        f, terms = work[i]
        q = {"initial": "TRUE"}
        if prior[i]["receipt"] == "unknown":
            q["receipt"] = "transfer"
        for k in ["member", "inconsistent", "detached"]:
            if prior[i].get(k) == "unknown":
                q[k] = terms[k]
        return solve(d / "retry" / i, f, q, "backward", 120, audit)

    keys = [i for i, a in prior.items() if "unknown" in a.values()]
    print("retry", len(keys), flush=True)
    with ThreadPoolExecutor(12) as pool:
        rows = dict(zip(keys, pool.map(run, keys), strict=True))
    emit(d / "retry.json", rows)
    print(Counter(r["answer"].get("receipt", "other") for r in rows.values()))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:] == ["--audit"])
