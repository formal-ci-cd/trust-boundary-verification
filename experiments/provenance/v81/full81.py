"""Unprojected CTL check of the primary property plus full model totality."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
import argparse, sys
from batch81 import read, require, digest, emit, check_solver, V, PIN, queries, design
from cli import verify


def main(a):
    check_solver()
    b = a.binary.resolve()
    d = a.root
    require(
        digest(b) == read(V / "v79/summary.json")["compiler"]
        and digest(d / "plan.json") == PIN,
        "pins",
    )
    plan = read(d / "plan.json")
    require(plan == dict(design()), "plan")
    stage = "pilot" if a.small else "grid"
    source = d / stage
    data = read(source / "records.json")
    if not a.small:
        require(plan.keys() == data.keys(), "cohort")
    dest = d / ("full-" + stage)
    if not a.audit:
        dest.mkdir()

    def check(k):
        record = data[k]
        if record["status"] != "tested":
            return dict(answer="unknown", status="not-compiled")
        base = source / k
        model = base / "pair.smv"
        mapping = base / "pair.smv.map.json"
        require(
            digest(model) == record["model"] and digest(mapping) == record["mapping"],
            "inputs",
        )
        m = read(mapping)
        q = queries(m, plan[k]["options"])
        require(q["place"] == "run_pair_placement", "property")
        reply = verify(b, model, dest / k, "ctl", a.timeout, a.audit)
        if reply["answer"] != "unknown":
            require(
                record["answers"]["place"] in (reply["answer"], "unknown"),
                "primary conflict",
            )
        return reply

    rows = {}
    with ThreadPoolExecutor(a.workers) as pool:
        for n, (k, r) in enumerate(zip(data, pool.map(check, data), strict=True), 1):
            rows[k] = r
            if n % 128 == 0:
                print(n, Counter(t["status"] for t in rows.values()), flush=True)
    emit(dest / "rows.json", rows)
    print(Counter((v["answer"], v["status"]) for v in rows.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("root", type=Path)
    p.add_argument("--small", action="store_true")
    p.add_argument("--audit", action="store_true")
    p.add_argument("--timeout", type=int, default=120)
    p.add_argument("--workers", type=int, default=12)
    main(p.parse_args())
