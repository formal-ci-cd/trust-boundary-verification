"""Pair BDD trials on regenerated, immutable two- and four-job synthetic examples."""

import argparse
import re
import resource
import shutil
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v121"), str(V / "v111")]
from totality import check, named, reduce_model
from trial121 import build, cohort, design99, digest, emit, read, require

NAMES = [
    "pr_placement_context",
    "pr_object_available",
    "pr_object_restored",
    "pr_object_restored_contents_write",
]
LIMIT = 900


def material():
    extra = dict(design99())
    data = {}
    plan = {}
    for family in ["two", "four"]:
        items, positions = cohort(family)
        data.update(items)
        for key, p in positions.items():
            args = p["options"]
            if family == "two":
                expect = [x == "reach" for x in p["expected"]]
            else:
                _, x = extra[key]
                expect = [
                    True,
                    any(x["store"]),
                    x["expected"]["external"] == "reach",
                    x["expected"]["scoped"] == "reach",
                ]
            opts = ["--step-limit", args[1], "--trace-pr-placement", "objects"]
            if "--assume-upload-input" in args:
                opts.append("--assume-upload-input")
            plan[key] = {
                "family": family,
                "files": p["files"],
                "options": opts,
                "expected": "".join("1" if x else "0" for x in expect),
            }
    require(len(data) == len(plan) == 132, "panel")
    return data, plan


def trial(d, model, coi, audit):
    if not audit:
        d.mkdir()
    cmds = d / "commands"
    text = (
        "set cone_of_influence\n" if coi else ""
    ) + f"read_model -i {model.resolve()}\ngo\n"
    queries = ["live159", *NAMES]
    for n in queries:
        text += f'echo START_{n}\ncheck_invar -s backward -p "!{n}"\n'
    text += "echo FINISHED159\nquit -x\n"
    log = d / "out.log"
    if not audit:
        cmds.write_text(text)
        r = named.run_process(["NuSMV", "-dynamic", "-int"], d, log, cmds, LIMIT)
        emit(d / "run.json", dict(model=digest(model), commands=digest(cmds), **r))
    r = read(d / "run.json")
    require(
        r["model"] == digest(model)
        and text == cmds.read_text()
        and r["commands"] == digest(cmds)
        and r["log"] == digest(log),
        "drift",
    )
    body = log.read_text(errors="replace")
    windows = re.findall(
        r"(?m)^(?:NuSMV > )*(START_\w+|FINISHED159|-- invariant [^\n]+)\s*$", body
    )
    ans = "unknown"
    status = "timeout" if r["timeout"] else "invalid"
    if (
        not r["timeout"]
        and not r["exit"]
        and len(windows) == 11
        and windows[-1] == "FINISHED159"
        and not re.search(
            r"\b(?:error|aborting|fatal|undefined|unknown command)\b",
            body,
            re.IGNORECASE,
        )
    ):
        result = ""
        for i, n in enumerate(queries):
            require(windows[i * 2] == "START_" + n, "sequence")
            hit = re.fullmatch(
                r"-- invariant !" + n + r"\s+is (true|false)\s*", windows[2 * i + 1]
            )
            require(hit, "query")
            result += "1" if hit[1] == "false" else "0"
        if result[0] == "1" and "01" not in result:
            status = "ok"
            ans = result[1:]
    return {
        "status": status,
        "answer": ans,
        "ms": r["elapsed_ms"],
        "rss": r["rss_bytes"],
        "log": r["log"],
    }


def one(b, root, k, files, entry, audit):
    d = root / k
    m = build(b, d, files, audit, entry["options"])
    require(
        isinstance(m, dict) and m["primary_property"] == "no_pr_object_restored",
        "primary",
    )
    original = (d / "pair.smv").read_text()
    idle, _ = reduce_model(original, len(m["ir"]["jobs"]))
    total = check(d / "idle", idle, audit)
    model = d / "probe.smv"
    augmented = original + "\nDEFINE\n  live159 := TRUE;\n"
    if not audit:
        model.write_text(augmented)
    require(model.read_text() == augmented and "live159" not in original, "identity")
    r = {
        "model": digest(model),
        "totality": total["status"],
        "expected": entry["expected"],
        "family": entry["family"],
    }
    for mode in ["full", "coi"] if int(digest(model)[0], 16) % 2 else ["coi", "full"]:
        r[mode] = trial(d / mode, model, mode == "coi", audit)
    return r


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("dest", type=Path)
    args.add_argument("--pin")
    args.add_argument("--binary", type=Path)
    args.add_argument("--audit", action="store_true")
    args.add_argument("--workers", type=int, default=24)
    args.add_argument("--freeze", action="store_true")
    a = args.parse_args()
    data, plan = material()
    p = a.dest / "plan.json"
    if a.freeze:
        emit(p, plan)
        print(digest(p))
        sys.exit()
    require(digest(p) == a.pin and read(p) == plan, "plan")
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    threading.stack_size(4 << 20)
    b = a.binary.resolve()
    rows = {}
    with ThreadPoolExecutor(a.workers) as pool:
        jobs = {
            pool.submit(one, b, a.dest, k, data[k], plan[k], a.audit): k
            for k in sorted(plan, reverse=True)
        }
        for future in as_completed(jobs):
            k = jobs[future]
            rows[k] = future.result()
            print(
                k,
                rows[k]["full"]["answer"],
                rows[k]["coi"]["answer"],
                rows[k]["expected"],
                flush=True,
            )
    report = {
        "rows": rows,
        "binary": digest(b),
        "solver": digest(Path(shutil.which("NuSMV"))),
        "plan": a.pin,
        "limit": LIMIT,
    }
    if not a.audit:
        emit(a.dest / "results.json", report)
    require(read(a.dest / "results.json") == report, "recount")
