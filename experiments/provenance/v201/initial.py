"""Independent clean replay, with a full-variable initial-domain check using -df."""

import resource
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v194"))
from factor import (
    PINS,
    build,
    check_one,
    design,
    need,
    parse_results,
    read,
    record,
    sha,
    trial,
)
from scaling189 import inspect


def one(p, q, b, k, r, audit):
    d = p / k
    names, out = build(d, b, r, audit, None)
    command = ["NuSMV", "-dynamic", "-dcx", "-df", "initial.smv"]
    m = trial(d, command, "initial_df", 300, audit, None)
    initial = parse_results(m, (d / "initial_df.log").read_text(), names[:1])
    out["initial"] = initial
    out["full"] = {"status": "not-measured"}
    for mode in ["coi", "simple"]:
        out[mode] = inspect(d, mode, names, 900, audit, None)
    out["accepted"] = [
        k
        for k in ["coi", "simple"]
        if out[k]["status"] == "ok"
        and initial["status"] == "ok"
        and out["totality"] == "total"
    ]
    out["mismatch"] = [
        mode
        for mode in out["accepted"]
        if out[mode]["answers"] != r["expected"][: 7 if mode == "simple" else 8]
    ]
    record(d / "row.json", out, audit)
    extra = check_one(q, p, k, r, b, audit)
    if not audit:
        print(
            k,
            initial["status"],
            initial["ms"],
            out["totality"],
            out["accepted"],
            extra["mismatch"],
            flush=True,
        )
    return out, extra


def main(prior, d, b, audit):
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    plan = design(PINS["long"][1])
    prev = read(prior / "metadata.json")
    need(
        PINS["long"][0] == prev["pin"] == sha(prior / "plan.json")
        and read(prior / "plan.json") == plan,
        "pin",
    )
    need(
        prev["binary"] == sha(b) and prev["solver"] == sha(Path(shutil.which("NuSMV"))),
        "identity",
    )
    p = d / "long"
    q = d / "factor"
    if not audit:
        d.mkdir()
        p.mkdir()
        q.mkdir()
    record(p / "plan.json", plan, audit)
    record(
        p / "metadata.json",
        {**prev, "limit": 900, "initial_df": 300, "full": "not-measured"},
        audit,
    )
    table = {}
    extra = {}
    with ThreadPoolExecutor(12) as pool:
        tasks = {
            pool.submit(one, p, q, b, k, plan[k], audit): k
            for k in sorted(plan, reverse=True)
        }
        for f in as_completed(tasks):
            k = tasks[f]
            table[k], extra[k] = f.result()
    record(p / "results.json", table, audit)
    record(q / "results.json", extra, audit)
    print(
        "accepted",
        sum(len(o["accepted"]) == 2 for o in table.values()),
        "coi; mismatches",
        sum(len(o["mismatch"]) for o in [*table.values(), *extra.values()]),
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:4]), "--audit" in sys.argv)
