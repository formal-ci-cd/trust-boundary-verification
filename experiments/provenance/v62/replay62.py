"""Single-depth SAT search. A missing bounded witness is never evidence of global safety."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path
import re
import resource
import shutil
import sys

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v59"))
sys.path.insert(0, str(V / "v60"))
from cohort60 import check_source
from distance import read, write, sha, require, MEM, named

LIMIT = 900
QUERIES = ("l2_target", "v16_joint")


def interpret(text, p, k):
    if re.search(r"\b(error|fatal|aborting|undefined)\b", text, re.I):
        return "unknown"
    marks = re.findall(r"^.*-- (?:no counterexample|specification).*$", text, re.M)
    if len(marks) != 1:
        return "unknown"
    headers = list(re.finditer(r"-> State: \d+\.(\d+) <-", text))
    if not headers:
        if marks[0].endswith(f"-- no counterexample found with bound {k} and no loop"):
            return "no-witness-at-bound"
        return "unknown"
    if not re.search(rf"-- specification\s+G !{p}\s+is false$", marks[0]):
        return "unknown"
    if [int(x[1]) for x in headers] != list(range(1, k + 2)):
        return "unknown"
    start = text[headers[0].end() : headers[1].start()]
    end = text[headers[-1].end() :]
    if f"    {p} = FALSE\n" not in start or f"    {p} = TRUE\n" not in end:
        return "unknown"
    if "    pc_j0 = done\n" not in end:
        return "unknown"
    return "witness"


def trial(a, args):
    case, p, offset = args
    row = a.prior["records"][case]
    k = row["n"] + offset
    src = a.first / case / "control"
    model = src / "q.smv"
    control = read(src / "row.json")
    require(
        control["base"] == row["model"] == sha(src.parent / "model.smv")
        and sha(model) == control["model"]
        and control["log"] == row["control"]["log"],
        "input",
    )
    rule = f"(member_receipt_0_untrusted & pc_j0 = done & outcome_j0_s{row['n'] + 2} = v73756363657373)"
    require(control["terms"] == {"initial": "TRUE", "joint": rule}, "prerequisite")
    command = f'read_model -i q.smv\ngo_bmc\ncheck_ltlspec_bmc_onepb -p "G !{p}" -l X -k {k}\nquit -x\n'
    name = f"{case}/{p}/{offset}"
    d = a.out / name
    if not a.audit:
        d.mkdir(parents=True)
        shutil.copyfile(model, d / "q.smv")
        (d / "commands").write_text(command)
        proc = named.run_process(
            ["NuSMV", "-int"], d, d / "solver.log", d / "commands", LIMIT
        )
        write(d / "run.json", proc)
    proc = read(d / "run.json")
    require(
        sha(d / "q.smv") == control["model"]
        and sha(d / "solver.log") == proc["log"]
        and (d / "commands").read_text() == command,
        "evidence",
    )
    result = (
        "timeout"
        if proc["timeout"]
        else "error"
        if proc["exit"]
        else interpret((d / "solver.log").read_text(errors="replace"), p, k)
    )
    expected = (
        "witness"
        if offset == 7 and (p == "v16_joint" or not row["replace"])
        else "no-witness-at-bound"
    )
    if not a.audit:
        print(name, result, proc["elapsed_ms"], flush=True)
    return name, dict(
        depth=k,
        expected=expected,
        result=result,
        query=sha(d / "commands"),
        model=control["model"],
        **proc,
    )


def main(a):
    resource.setrlimit(resource.RLIMIT_AS, (MEM, MEM))
    if not a.audit:
        a.out.mkdir()
    a.prior = read(a.first / "summary.json")
    require(
        check_source(a) and a.prior["solver"] == sha(Path(shutil.which("NuSMV"))),
        "corpus",
    )
    keys = [
        k for k, r in a.prior["records"].items() if not a.pilot or r["n"] in (0, 26)
    ]
    tasks = list(product(keys, QUERIES, (6, 7)))
    with ThreadPoolExecutor(8) as pool:
        rows = dict(pool.map(lambda t: trial(a, t), tasks))
    summary = dict(
        solver=a.prior["solver"],
        source=sha(a.first / "summary.json"),
        limit=LIMIT,
        queries=len(rows),
        counts=Counter(r["result"] for r in rows.values()),
        mismatches=[
            k
            for k, r in rows.items()
            if r["result"] in ("witness", "no-witness-at-bound")
            and r["result"] != r["expected"]
        ],
        records=rows,
    )
    dest = a.out / "summary.json"
    if not a.audit:
        write(dest, summary)
    require(read(dest) == summary, "audit")
    print(summary["counts"], summary["mismatches"][:10])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("first", "out"):
        p.add_argument(k, type=Path)
    p.add_argument("--audit", action="store_true")
    p.add_argument("--new-timings", action="store_true")
    p.add_argument("--pilot", action="store_true")
    main(p.parse_args())
