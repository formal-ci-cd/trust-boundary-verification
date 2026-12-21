"""Totality under a subset of input choices; no safety verdict is computed here."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import sys, threading, resource, argparse

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v126"), str(V / "v111")]
from compare126 import inputs, digest, emit, require, read, check_solver
from totality import reduce_model, check


def main(a):
    check_solver()
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    threading.stack_size(4 << 20)
    data = {}
    totals = {}
    for group in ("two", "four"):
        count = 2 if group == "two" else 4
        plan, models = inputs(a.source, group)
        for key, r in plan.items():
            require(len(r["jobs"]) == count, "jobs")
            data[key] = (count, models / key / "pair.smv")
    require(len(data) == 132, "cases")

    def one(key):
        n, m = data[key]
        idle, states = reduce_model(m.read_text(), n)
        ok = check(a.root / (key + "-idle"), idle, a.audit)
        neg = check(
            a.root / (key + "-blocked"), idle + "TRANS pc_j0 != done\n", a.audit
        )
        return dict(original=digest(m), jobs=n, vars=states, idle=ok, negative=neg)

    rows = {}
    with ThreadPoolExecutor(10) as pool:
        tasks = {pool.submit(one, k): k for k in data}
        for f in as_completed(tasks):
            rows[tasks[f]] = f.result()
            if len(rows) % 16 == 0:
                print(len(rows), flush=True)
    emit(a.root / "rows.json", rows)
    for n in (2, 4):
        rs = [r for r in rows.values() if r["jobs"] == n]
        totals[str(n)] = dict(
            cases=len(rs),
            idle=Counter(r["idle"]["status"] for r in rs),
            negative=Counter(r["negative"]["status"] for r in rs),
            max_seconds=max(r["idle"]["ms"] for r in rs) / 1000,
        )
    emit(
        a.root / "summary.json",
        dict(groups=totals, records=digest(a.root / "rows.json")),
    )
    print(totals)


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("source", type=Path)
    a.add_argument("root", type=Path)
    a.add_argument("--audit", action="store_true")
    main(a.parse_args())
