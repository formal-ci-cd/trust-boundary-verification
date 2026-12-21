"""Recompile the corrected long cohort before comparing responses for the very same model."""

from pathlib import Path
import sys, threading, resource, argparse, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v126"))
from compare126 import inputs, digest, emit, read, require, solve, check_solver, NAMES
from trial121 import cohort, build
from cli113 import one

sys.path.insert(0, str(V / "v111"))
from totality import reduce_model, check

BUILD = "25c12031fd6440ff525fa0e52ffad45d88522d58abc3ea4133d18dedf02c7a37"


def run(a):
    b = a.binary.resolve()
    require(digest(b) == BUILD, "binary")
    check_solver()
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    threading.stack_size(4 << 20)
    d = a.root / a.phase
    if not a.audit:
        d.mkdir()
    data = {}
    if a.phase != "models":
        p = a.root / "models/rows.json"
        require(
            digest(p)
            == "6f9947368883aa2833370d60b7cd9413d1141caa39a78874a5f1e4efc4340e11",
            "current set",
        )
        current = read(p)
    for group in ("two", "four") if a.phase == "models" else ("two",):
        plan, old = inputs(a.archive, group)
        before = read(old / "rows.json")
        f, _ = cohort(group)
        for key, r in plan.items():
            if a.phase == "delta" and current[key]["identical"]:
                continue
            data[key] = (group, r, f[key], before[key])

    def job(k):
        family, r, f, prior = data[k]
        folder = a.root / "models" / k
        smv = folder / "pair.smv"
        m = smv.with_suffix(".smv.map.json")
        if a.phase == "models":
            doc = build(b, folder, f, a.audit, r["options"])
            require(isinstance(doc, dict), "compile")
            ids = dict(model=digest(smv), mapping=digest(m))
            return dict(**ids, identical=ids == prior, group=family)
        ids = dict(model=digest(smv), mapping=digest(m))
        require(
            dict(**ids, identical=ids == prior, group=family) == current[k],
            "registered",
        )
        if a.phase == "delta":
            response = one(b, folder, d / k, ids, 10800, a.audit)
            idle, _ = reduce_model(smv.read_text(), 2)
            positive = check(d / (k + "-idle"), idle, a.audit)
            negative = check(
                d / (k + "-blocked"), idle + "TRANS pc_j0 != done\n", a.audit
            )
            return dict(
                **response,
                match=response["answer"] == r["expected"],
                idle=positive,
                negative=negative,
            )
        x = solve(
            d / k,
            smv,
            {"initial": "TRUE", **{q: q for q in NAMES}},
            "backward",
            1200,
            a.audit,
        )
        ans = (
            [x["answer"][q] for q in NAMES]
            if not x["exit"] and not x["timeout"] and x["answer"]["initial"] == "reach"
            else ["unknown"] * 4
        )
        return dict(
            answer=ans,
            match=ans == r["expected"],
            ms=x["ms"],
            rss=x["rss"],
            log=x["log"],
            timeout=x["timeout"],
        )

    rows = {}
    with ThreadPoolExecutor(a.workers) as pool:
        tasks = {
            pool.submit(job, k): k
            for k in sorted(data, key=lambda k: -sum(data[k][1]["jobs"]))
        }
        for i, t in enumerate(as_completed(tasks), 1):
            rows[tasks[t]] = t.result()
            if i % 6 == 0:
                print(time.strftime("%X"), i, flush=True)
    emit(d / "rows.json", rows)
    print(
        a.phase,
        Counter(
            r["match"] if a.phase != "models" else (r["group"], r["identical"])
            for r in rows.values()
        ),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "archive", "root"):
        p.add_argument(k, type=Path)
    p.add_argument("phase", choices=["models", "current", "delta"])
    p.add_argument("--audit", action="store_true")
    p.add_argument("--workers", type=int, default=10)
    run(p.parse_args())
