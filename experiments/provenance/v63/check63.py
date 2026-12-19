"""Recheck the SAT prerequisite of the longer synthetic cases with backward BDD."""

from pathlib import Path
import argparse
import re
import shutil
import resource
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
import sys

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v59"))
sys.path.insert(0, str(V / "v60"))
from cohort60 import check_source
from distance import named, recipes, assess, sha, read, write, require, MEM

LIMIT = 5400


def trace(log, term, row):
    part = log.split(f"BEGIN_{term}_V16")[1].split(f"END_{term}_V16")[0]
    states = re.split(r"-> State: \d+\.\d+ <-", part)[1:]
    final = {}
    first = {}
    for n, state in enumerate(states):
        for k, v in re.findall(
            r"^\s*(\S+) = (\S+)$", state.split("-> Input:")[0], re.M
        ):
            final[k] = v
            if v == "TRUE":
                first.setdefault(k, n)
    require(
        first["object_0"] < first["member_receipt_0_untrusted"] < len(states) - 1,
        "order",
    )
    require(
        final["pc_j0"] == "done" and final["member_receipt_0_untrusted"] == "TRUE",
        "receipt and completion",
    )
    if term == "target":
        # COI may drop the outcome symbol for this standalone target.
        require(final["l2_target"] == "TRUE", "L2")
    else:
        require(
            final[f"outcome_j0_s{row['n'] + 2}"] == "v73756363657373"
            and final["v16_joint"] == "TRUE",
            "read completed",
        )
    require(len(states) - 1 >= row["n"] + 7, "distance")
    return len(states) - 1


def trial(a, case):
    key, term = case
    row = a.prior["records"][key]
    src = a.first / key
    d = a.out / key / term
    model = src / "model.smv"
    require(
        sha(model) == row["model"]
        and sha(src / "model.smv.map.json") == row["mapping"],
        "base",
    )
    terms = {
        "initial": "TRUE",
        term: "l2_target"
        if term == "target"
        else f"(member_receipt_0_untrusted & pc_j0 = done & outcome_j0_s{row['n'] + 2} = v73756363657373)",
    }
    if not a.audit:
        d.mkdir(parents=True)
        write(d / "row.json", named.check(d, model, terms, "backward", 0, LIMIT, True))
    if term == "joint":
        require(sha(d / "q.smv") == sha(src / "control/q.smv"), "identical query input")
    recipes.parse((d / "commands").read_text(), terms.keys(), 0, True)
    answers = assess.verify_direct(d, model, terms, True)
    rec = read(d / "row.json")
    value = "timeout" if rec["timeout"] else "error" if rec["exit"] else answers[term]
    length = (
        trace((d / "result.log").read_text(), term, row) if value == "reach" else None
    )
    if not a.audit:
        print(key, term, value, length, rec["elapsed_ms"], flush=True)
    return key + "/" + term, dict(
        result=value,
        transitions=length,
        **{
            k: rec[k]
            for k in (
                "log",
                "commands",
                "model",
                "elapsed_ms",
                "cpu_ms",
                "rss_bytes",
                "exit",
            )
        },
    )


def main(a):
    resource.setrlimit(resource.RLIMIT_AS, (MEM, MEM))
    if not a.audit:
        a.out.mkdir()
    a.prior = read(a.first / "summary.json")
    require(
        check_source(a) and a.prior["solver"] == sha(Path(shutil.which("NuSMV"))),
        "input",
    )
    pinned = read(V / "v60/xeon-first.json")["records"]
    tasks = [
        (k, "joint") for k, r in pinned.items() if r["control"]["answer"] == "unknown"
    ]
    tasks += [
        (k, "target")
        for k, r in pinned.items()
        if r["n"] == 256 and r["bdd"]["answer"] == "unknown"
    ]
    require(len(tasks) == 22, "grid")
    if a.pilot:
        tasks = [
            ("000-artifact-keep", "joint"),
            ("000-cache-keep", "target"),
            ("008-artifact-replace", "joint"),
        ]
    with ThreadPoolExecutor(8) as pool:
        rows = dict(pool.map(lambda c: trial(a, c), tasks))
    totals = dict(
        source=sha(a.first / "summary.json"),
        solver=a.prior["solver"],
        limit=LIMIT,
        counts=Counter(r["result"] for r in rows.values()),
        rows=rows,
    )
    p = a.out / "summary.json"
    if not a.audit:
        write(p, totals)
    require(read(p) == totals, "audit")
    print(totals["counts"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("first", "out"):
        p.add_argument(k, type=Path)
    p.add_argument("--audit", action="store_true")
    p.add_argument("--new-timings", action="store_true")
    p.add_argument("--pilot", action="store_true")
    main(p.parse_args())
