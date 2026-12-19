"""Longer inert step sequences, fixed receipt, same target and a matched overwrite."""

import argparse
import json
import re
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v49"))
from design import Case, render, sha, write
from run import named, read, require, recipes, assess

SIZES = [0, 8, 16, 24, 25, 26, 32, 48, 64, 96, 128, 192, 256]
MODES = ["sat", "deep", "bdd"]
MEM = 10 * 1024**3


def yaml(n, cache, overwrite):
    base = render(
        Case(cache, True, True, True, True, True, overwrite, True, False, False), "base"
    )
    token = "      - run: echo blue > "
    require(base.count(token) == 1, "source")
    return base.replace(token, "      - run: echo blue > pad.txt\n" * n + token)


def timing(r):
    return {k: r[k] for k in ("elapsed_ms", "cpu_ms", "rss_bytes", "exit", "timeout")}


def direct(a, d, mode, n, limit):
    dest = d / mode
    model = d / "model.smv"
    sat = mode != "bdd"
    bound = max(40, n + 16) if mode == "deep" else 32 if sat else None
    commands = [
        "verify",
        str(model.resolve()),
        "--log",
        "solver.log",
        "--timeout",
        str(limit),
        "--safety-only",
        "sat" if sat else "bdd",
    ]
    if mode == "deep":
        commands += ["--sat-bound", str(bound)]
    if not a.audit:
        dest.mkdir()
        r = named.run_process([a.binary, *commands], dest, dest / "output", None, None)
        write(
            dest / "run.json",
            dict(
                arguments=commands,
                process=r,
                solverlog=sha(dest / "solver.log"),
                model=sha(model),
            ),
        )
    job = read(dest / "run.json")
    require(
        job["arguments"] == commands
        and sha(dest / "output") == job["process"]["log"]
        and sha(dest / "solver.log") == job["solverlog"]
        and job["model"] == sha(model),
        "verify",
    )
    text = (dest / "solver.log").read_text(errors="replace")
    before, tail = text.rsplit("--- safety-only result ---\n", 1)
    log, script = before.rsplit("--- safety-only commands ---\n", 1)
    value = json.loads(tail)
    require(
        value["expression"] == "AG !l2_target"
        and value["bound"] == bound
        and not value["totality_checked"],
        "query",
    )
    check = (
        f"check_invar_bmc_inc -a zigzag -k {bound}"
        if sat
        else "check_invar -s backward"
    )
    require(
        script.count(check + ' -p "') == 2
        and script.count("tbv_primary_target") == 1
        and script.count("tbv_initial_probe") == 1,
        "script",
    )
    status = value["status"]
    report = dict(
        **timing(job["process"]),
        status=status,
        answer=value["reachability"],
        bound=bound,
        log=job["solverlog"],
        seconds=value["seconds"],
    )
    if status == "completed-safety-only":
        require(
            read(dest / "output") == value
            and not job["process"]["exit"]
            and value["initial_states_nonempty"] is True
            and value["exit_code"] == 0,
            "adopt",
        )
        [target] = log.split("TBV_WINDOW_TARGET")[1:]
        trace = target.split("TBV_WINDOW_DONE")[0]
        truth = re.findall(r"-- invariant !tbv_primary_target\s+is (true|false)", trace)
        require(
            truth == ["false" if report["answer"] == "reachable" else "true"],
            "polarity",
        )
        if report["answer"] == "reachable":
            length = trace.count("-> State:") - 1
            require(length >= 1, "path")
            report["transitions"] = length
    else:
        require(report["answer"] == "unknown", "unresolved")
    return report


def trial(a, t):
    n, cache, overwrite = t
    label = (
        f"{n:03}-"
        + ("cache" if cache else "artifact")
        + ("-replace" if overwrite else "-keep")
    )
    d = a.out / label
    src = yaml(n, cache, overwrite)
    args = [
        "compile",
        "input.yml",
        "--output",
        "model.smv",
        "--operation-outcome",
        "true",
        "--trace-lineage",
        "object_0:color.txt",
        "--lineage-receipt",
        "0:0",
        "--l2-site",
        f"0:{2 + n}",
        "--trace-write-scope",
        "contents",
        "--run",
        "run0",
        "--fork",
        "false",
    ]
    if a.step_limit is not None:
        args += ["--step-limit", str(a.step_limit)]
    if not a.audit:
        d.mkdir()
        (d / "input.yml").write_text(src)
        build = named.run_process([a.binary, *args], d, d / "compile.log")
        write(d / "build.json", dict(flags=args, build=build))
    b = read(d / "build.json")
    require(
        b["flags"] == args
        and b["build"]["log"] == sha(d / "compile.log")
        and (d / "input.yml").read_text() == src,
        "compile",
    )
    row = dict(
        n=n,
        cache=cache,
        replace=overwrite,
        expected="unreachable" if overwrite else "reachable",
        compile=timing(b["build"]),
        input=sha(d / "input.yml"),
    )
    if b["build"]["exit"]:
        return label, row
    model = d / "model.smv"
    p = d / "model.smv.map.json"
    m = read(p)
    [rec] = m["member_receipts"]
    require(
        m["ir"]["jobs"][0]["id"] == "consume"
        and m["objects"][0]["cache"] == cache
        and m["l2_target"]["read_step"] == n + 2
        and m["primary_property"] == "no_l2_target",
        "sites",
    )
    row.update(model=sha(model), mapping=sha(p), size=model.stat().st_size)
    ctrl = d / "control"
    terms = dict(
        initial="TRUE",
        joint=f"({rec['untrusted']} & pc_j0 = done & outcome_j0_s{n + 2} = v73756363657373)",
    )
    depth = max(40, n + 16)
    if not a.audit:
        ctrl.mkdir()
        write(
            ctrl / "row.json",
            named.check(ctrl, model, terms, "sat", depth, a.limit, True),
        )
    recipes.parse((ctrl / "commands").read_text(), terms.keys(), depth, True)
    r = read(ctrl / "row.json")
    answer = assess.verify_direct(ctrl, model, terms, True)
    row["control"] = dict(
        **timing(r),
        answer="unknown" if r["timeout"] or r["exit"] else answer["joint"],
        log=r["log"],
    )
    for mode in MODES if (n % 2 == 0) == cache else reversed(MODES):
        row[mode] = direct(a, d, mode, n, a.limit)
    if not a.audit:
        print(
            label,
            row["control"]["answer"],
            [row[k]["status"] for k in MODES],
            flush=True,
        )
    return label, row


def main(a):
    resource.setrlimit(resource.RLIMIT_AS, (MEM, MEM))
    if not a.audit:
        a.out.mkdir()
    work = list(
        product([0, 25, 26] if a.pilot else SIZES, (False, True), (False, True))
    )
    with ThreadPoolExecutor(a.workers) as pool:
        rows = dict(pool.map(lambda t: trial(a, t), work))
    summary = dict(
        binary=sha(a.binary),
        solver=sha(Path(shutil.which("NuSMV"))),
        limit=a.limit,
        memory=MEM,
        records=rows,
        counts={},
        mismatches=[],
    )
    if a.step_limit is not None:
        summary["step_limit"] = a.step_limit
    for k, r in rows.items():
        if "model" not in r:
            continue
        for mode in MODES:
            x = r[mode]
            if x["answer"] not in ("unknown", r["expected"]):
                summary["mismatches"].append([k, mode, "polarity"])
            if "transitions" in x and x["transitions"] < r["n"] + 7:
                summary["mismatches"].append([k, mode, "distance"])
    for method in MODES + ["control"]:
        summary["counts"][method] = Counter(
            r.get(method, {}).get("answer", "compile-error") for r in rows.values()
        )
    p = a.out / "summary.json"
    if not a.audit:
        write(p, summary)
    require(read(p) == summary, "summary")
    print(summary["counts"], summary["mismatches"], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--limit", type=int, default=300)
    p.add_argument("--step-limit", type=int)
    p.add_argument("--pilot", action="store_true")
    p.add_argument("--audit", action="store_true")
    p.add_argument("--workers", type=int, default=6)
    args = p.parse_args()
    args.binary = args.binary.resolve()
    main(args)
