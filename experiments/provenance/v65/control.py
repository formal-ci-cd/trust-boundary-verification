"""Independent full-variable BDD run of the prerequisite omitted by the primary checks."""

import argparse
import resource
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import sys

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v63"))
sys.path.insert(0, str(V / "v60"))
from cohort60 import check_source
from check63 import trace, read, write, require, sha, MEM, named, assess, LIMIT

CMD = """read_model -i q.smv
go
dynamic_var_ordering -e sift
echo BEGIN_initial_V16
check_invar -s backward -p "!v16_initial"
echo END_initial_V16
echo BEGIN_joint_V16
check_invar -s backward -p "!v16_joint"
echo END_joint_V16
quit -x
"""


def trial(a, key):
    row = a.prior["records"][key]
    src = a.first / key
    d = a.out / key
    model = src / "model.smv"
    p = src / "control"
    prev = read(p / "row.json")
    require(
        sha(model) == row["model"] == prev["base"]
        and sha(p / "q.smv") == prev["model"]
        and prev["log"] == row["control"]["log"],
        "base",
    )
    terms = {
        "initial": "TRUE",
        "joint": f"(member_receipt_0_untrusted & pc_j0 = done & outcome_j0_s{row['n'] + 2} = v73756363657373)",
    }
    require(prev["terms"] == terms, "query")
    if not a.audit:
        d.mkdir()
        shutil.copyfile(p / "q.smv", d / "q.smv")
        (d / "commands").write_text(CMD)
        raw = named.run_process(
            ["NuSMV", "-int"], d, d / "result.log", d / "commands", LIMIT
        )
        raw.update(
            base=sha(model),
            terms=terms,
            model=sha(d / "q.smv"),
            commands=sha(d / "commands"),
            answers=named.decode(
                (d / "result.log").read_text(errors="replace"),
                list(terms),
                raw["timeout"] or raw["exit"],
            ),
        )
        write(d / "row.json", raw)
    r = read(d / "row.json")
    require(
        (d / "commands").read_text() == CMD and sha(d / "q.smv") == prev["model"],
        "stream",
    )
    result = assess.verify_direct(d, model, terms, True)
    status = "timeout" if r["timeout"] else "error" if r["exit"] else result["joint"]
    length = (
        trace((d / "result.log").read_text(), "joint", row)
        if status == "reach"
        else None
    )
    if not a.audit:
        print(key, status, length, r["elapsed_ms"], flush=True)
    return key, dict(
        result=status,
        length=length,
        **{
            k: r[k]
            for k in (
                "elapsed_ms",
                "cpu_ms",
                "rss_bytes",
                "exit",
                "commands",
                "model",
                "log",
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
    tasks = [k for k, r in pinned.items() if r["control"]["answer"] == "unknown"]
    require(len(tasks) == 20, "grid")
    if a.pilot:
        tasks = ["000-artifact-keep", "008-cache-replace"]
    with ThreadPoolExecutor(8) as pool:
        rows = dict(pool.map(lambda k: trial(a, k), tasks))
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
