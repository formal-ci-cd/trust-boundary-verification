"""Check the frozen Cache controls and audit both query streams."""

import argparse
import shutil
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

from design56 import sha, write
from run import read, require, named, assess, recipes, binding, SMALL

PLAN = "59ca21db372812b79f400f9b53930e9fee0a33e4abd98078d89b812122c297d9"


def trial(a, args):
    label, mode, k = args
    row = a.plan[k]
    expected = row[label][mode]
    spec = row["case"]
    source = a.input / f"{label}-{k}.yml"
    require(sha(source) == row[label]["sha"], "input")
    d = a.out / label / mode / k
    if not a.audit:
        d.mkdir(parents=True)
        shutil.copyfile(source, d / "input.yml")
        index = named.run_process(
            [a.binary, "compile", "input.yml", "--output", "index.smv"],
            d,
            d / "index.log",
            None,
            120,
        )
        write(d / "index.json", index)
    i = read(d / "index.json")
    require(
        sha(d / "input.yml") == sha(source) and sha(d / "index.log") == i["log"],
        "index",
    )
    if i["exit"] or i["timeout"]:
        return dict(status="index")
    jobs = read(d / "index.smv.map.json")["ir"]["jobs"]
    [b] = [j for j, job in enumerate(jobs) if job["id"] == "consume"]
    [p] = [j for j, job in enumerate(jobs) if job["id"] == "produce"]
    flags = [
        "compile",
        "input.yml",
        "--output",
        "model.smv",
        "--operation-outcome",
        "true",
        "--branch-cache-kind",
        "--trace-lineage",
        "object_0:.",
        "--lineage-receipt",
        f"{b}:0",
        "--l2-site",
        f"{b}:{2 + int(spec['indirect'])}",
        "--trace-write-scope",
        "contents",
        "--opaque-flow",
        "per-output",
        "--run",
        "run0",
        "--fork",
        "false",
    ]
    if mode == "off":
        flags += ["--no-opaque-reads"]
    if not a.audit:
        build = named.run_process([a.binary, *flags], d, d / "compile.log", None, 120)
        write(d / "build.json", dict(flags=flags, build=build))
    r = read(d / "build.json")
    require(
        r["flags"] == flags and sha(d / "compile.log") == r["build"]["log"],
        "build conditions",
    )
    if r["build"]["exit"] or r["build"]["timeout"]:
        return dict(status="compile")
    model = d / "model.smv"
    m = read(d / "model.smv.map.json")
    require(m["l2_target"]["opaque_reads_allowed"] == (mode == "on"), "read mode")
    terms = binding(m, spec)
    [o] = m["object_receipts"]
    [member] = m["member_receipts"]
    require(
        member["root_file"]
        and member["destination"] == "/workspace/store/color.txt"
        and o["object"] == member["object"] == "object_0"
        and o["job"] == b
        and o["step"] == 0,
        "member",
    )
    cond = m["cache_kind_conditions"].get("object_0")
    require(
        (cond is not None) == (label == "assumed")
        and member.get("cache_kind_condition") == cond,
        "type",
    )
    kind = cond or "TRUE"
    terms.update(
        whole=o["received"],
        whole_untyped=f"({o['received']} & !{kind})",
        leak=f"(!{kind} & ({terms['receipt']} | {terms['untrusted']} | {terms['origin_use']} | l2_target))",
        miss_after_success=f"(pc_j{p} = done & !object_0)",
    )
    require(set(terms) == set(expected), "terms")
    result = dict(
        model=sha(model), mapping=sha(d / "model.smv.map.json"), status="inspected"
    )
    for method in ("sat", "backward"):
        t = d / method
        if not a.audit:
            t.mkdir()
            write(t / "row.json", named.check(t, model, terms, method, 24, 120, True))
        recipes.parse(
            (t / "commands").read_text(),
            terms.keys(),
            24 if method == "sat" else 0,
            True,
        )
        ans = assess.verify_direct(t, model, terms, True)
        raw = read(t / "row.json")
        result[method] = dict(
            answers=ans, timeout=raw["timeout"], exit=raw["exit"], log=raw["log"]
        )
    return result


def main(a):
    require(sha(a.input / "plan.json") == PLAN, "expectations")
    a.plan = read(a.input / "plan.json")
    keys = sorted(a.plan) if not a.small else ["1" + k[1:] for k in SMALL]
    tasks = list(product(["written", "assumed"], ["on", "off"], keys))
    if not a.audit:
        a.out.mkdir()
    rows = {}
    stats = {}
    mismatch = []
    with ThreadPoolExecutor(a.workers) as pool:
        for task, r in zip(tasks, pool.map(lambda x: trial(a, x), tasks), strict=True):
            label, mode, k = task
            case = "/".join(task)
            rows[case] = r
            if len(rows) % 128 == 0:
                print(len(rows), flush=True)
            if r["status"] != "inspected":
                mismatch.append([case, r["status"]])
                continue
            for method in ("sat", "backward"):
                actual = r[method]
                if actual["timeout"] or actual["exit"]:
                    mismatch.append([case, method, "solver"])
                bucket = stats.setdefault(f"{label}/{mode}/{method}", {})
                for name, want in a.plan[k][label][mode].items():
                    got = actual["answers"][name]
                    bucket.setdefault(name, Counter())[got] += 1
                    if got != want:
                        mismatch.append([case, method, name, want, got])
    report = dict(
        binary=sha(a.binary),
        solver=sha(Path(shutil.which("NuSMV"))),
        expectations=PLAN,
        trials=len(rows),
        outcomes=Counter(r["status"] for r in rows.values()),
        mismatch=mismatch,
        by_term=stats,
    )
    for n, v in [("rows", rows), ("summary", report)]:
        p = a.out / (n + ".json")
        if not a.audit:
            write(p, v)
        require(read(p) == v, n)
    print(report["outcomes"], "disagreements", len(mismatch), mismatch[:3], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for n in ("binary", "input", "out"):
        p.add_argument(n, type=Path)
    p.add_argument("--workers", type=int, default=10)
    p.add_argument("--small", action="store_true")
    p.add_argument("--audit", action="store_true")
    a = p.parse_args()
    a.binary = a.binary.resolve()
    main(a)
