"""Selected staged queries on archived, asymmetric four-job models."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import sys, resource, time, argparse

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v99"), str(V / "v101")]
from stages import extract, NAMES, verify
from predict import design99, read, require, emit, digest, check_solver, build, solve


def main(a):
    check_solver()
    resource.setrlimit(resource.RLIMIT_AS, (5 << 30, 5 << 30))
    b = a.binary.resolve()
    require(
        digest(b) == "22dbb4d2d5f832b81ec4bcd9296950e2b06e18c13a0a8d47903a309022e96962",
        "compiler",
    )
    d = a.root
    data = dict(design99())
    require(
        digest(a.prev / "plan.json")
        == "8055d307ad85c28e607c4105f47f33e6480f8af1882462664aaa5830d04f5760"
        and read(a.prev / "plan.json") == {k: v for k, (f, v) in data.items()},
        "inputs",
    )
    before = read(a.prev / "models/rows.json")
    base = d / a.stage
    if not a.audit:
        base.mkdir(parents=True)
    models = {} if a.stage == "models" else read(d / "models/rows.json")

    def one(k):
        f, x = data[k]
        old = a.prev / "models" / k
        require(
            digest(old / "pair.smv") == before[k]["model"]
            and all((old / n).read_bytes() == v for n, v in f.items()),
            "bytes",
        )
        i = x["index"]
        source = d / "models" / k
        m = source / "pair.smv"
        j = m.with_suffix(".smv.map.json")
        out = base / k
        if a.stage == "models":
            opts = [
                "--step-limit",
                "171",
                "--trace-pr-placement",
                "stages",
                "--trace-lineage",
                f"object_{i}:sample.txt",
                "--lineage-receipt",
                f"{2 + i}:{x['sizes'][i]}",
            ]
            meta = build(b, source, f, a.audit, opts)
            require(
                isinstance(meta, dict)
                and meta["primary_property"] == "no_pr_placement",
                "build",
            )
            [p] = [
                s
                for s in meta["run_pair"]["placements"]
                if s["placed"] == meta["run_pair"]["selected"]
            ]
            require(
                p["receipt"]["object"] == f"object_{i}"
                and p["receipt"]["job"] == 2 + i,
                "binding",
            )
            return dict(model=digest(m), mapping=digest(j))
        require(
            digest(m) == models[k]["model"] and digest(j) == models[k]["mapping"],
            "hash",
        )
        if a.stage == "ctl":
            status = verify(b, m, out, "ctl", 1200, a.audit)
            if status["answer"] == "unknown":
                ans = ["unknown"] * 4
            else:
                ans = extract(read(out / "answer.json"))
        else:
            status = solve(
                out,
                m,
                {"initial": "TRUE", **{q: q for q in NAMES}},
                "backward",
                1200,
                a.audit,
            )
            ans = (
                [status["answer"][q] for q in NAMES]
                if status["answer"]["initial"] == "reach"
                else ["unknown"] * 4
            )
        expect = [
            "reach",
            "reach" if x["store"][i] else "unreachable",
            x["expected"]["scoped"],
            x["expected"]["scoped"],
        ]
        row = dict(result=ans, expected=expect, details=status, match=ans == expect)
        emit(out / "evaluation.json", row)
        return row

    keys = sorted(data, key=lambda k: -sum(data[k][1]["sizes"]))
    results = {}
    with ThreadPoolExecutor(a.workers) as pool:
        jobs = {pool.submit(one, k): k for k in keys}
        for i, f in enumerate(as_completed(jobs), 1):
            results[jobs[f]] = f.result()
            if i % 4 == 0:
                print(
                    time.strftime("%X"),
                    i,
                    Counter(x.get("match") for x in results.values()),
                    flush=True,
                )
    emit(base / "rows.json", results)
    print(Counter(x.get("match") for x in results.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "prev", "root"):
        p.add_argument(k, type=Path)
    p.add_argument("stage", choices=["models", "coi", "ctl"])
    p.add_argument("--audit", action="store_true")
    p.add_argument("--workers", type=int, default=16)
    main(p.parse_args())
