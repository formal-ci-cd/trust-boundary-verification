"""Alternate solver order on otherwise identical primary-check inputs."""

import argparse
import re
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v59"))
sys.path.insert(0, str(V / "v60"))
from cohort60 import check_source
from distance import MEM, named, read, write, require, sha


def answer(text, proc):
    if proc["timeout"]:
        return "timeout", None
    if proc["exit"]:
        return "error", None
    require(
        not re.search(r"\b(error|fatal|undefined|aborting)\b", text, re.I), "diagnostic"
    )
    windows = re.split("TBV_WINDOW_(?:INITIAL|TARGET|DONE)", text)
    require(
        len(windows) == 4
        and re.findall(
            r"-- invariant\s+!tbv_initial_probe\s+is (true|false)", windows[1]
        )
        == ["false"],
        "initial",
    )
    [label] = re.findall(
        r"-- invariant\s+!tbv_primary_target\s+is (true|false)", windows[2]
    )
    if label == "true":
        return "unreachable", None
    n = windows[2].count("-> State:") - 1
    require(n > 0 and "l2_target = TRUE" in windows[2], "trace")
    return "reachable", n


def one(a, job):
    key, flip = job
    src = a.first / key
    case = a.spec[key]
    require(
        sha(src / "model.smv") == case["model"]
        and sha(src / "bdd/solver.log") == case["bdd"]["log"],
        "original",
    )
    model = (
        (src / "model.smv").read_text()
        + "\nDEFINE\n  tbv_initial_probe := TRUE;\n  tbv_primary_target := l2_target;\n"
    )
    base = (
        (src / "bdd/solver.log")
        .read_text()
        .split("--- safety-only commands ---\n")[1]
        .split("\n--- safety-only result ---")[0]
    )
    require(
        base.startswith("read_model -i input.smv\ngo\ndynamic_var_ordering -e sift\n")
        and base.count("check_invar -s backward") == 2
        and base.endswith("quit -x\n"),
        "script",
    )
    records = {}
    for rep in (0, 1):
        for idx in (0, 1):
            reduce = bool(rep ^ flip ^ idx)
            mode = "coi" if reduce else "original"
            cmd = ("set cone_of_influence\n" if reduce else "") + base
            d = a.out / key / str(rep) / mode
            if not a.audit:
                d.mkdir(parents=True)
                (d / "input.smv").write_text(model)
                (d / "commands").write_text(cmd)
                proc = named.run_process(
                    ["NuSMV", "-int"], d, d / "solver.log", d / "commands", 300
                )
                write(d / "proc.json", proc)
            raw = read(d / "proc.json")
            require(
                (d / "input.smv").read_text() == model
                and (d / "commands").read_text() == cmd
                and sha(d / "solver.log") == raw["log"],
                "files",
            )
            status, length = answer((d / "solver.log").read_text(errors="replace"), raw)
            if not a.audit:
                print(key, rep, mode, status, raw["elapsed_ms"], flush=True)
            records[f"{key}/{rep}/{mode}"] = dict(
                result=status,
                order=idx,
                length=length,
                model=sha(d / "input.smv"),
                commands=sha(d / "commands"),
                **raw,
            )
    return records


def main(a):
    resource.setrlimit(resource.RLIMIT_AS, (MEM, MEM))
    if not a.audit:
        a.out.mkdir()
    src = read(a.first / "summary.json")
    require(
        check_source(a) and sha(Path(shutil.which("NuSMV"))) == src["solver"],
        "cohort",
    )
    a.spec = src["records"]
    keys = [k for k, r in a.spec.items() if not a.pilot or r["n"] == 0]
    jobs = [(k, (i // 2 + i) % 2) for i, k in enumerate(keys)]
    all_rows = {}
    with ThreadPoolExecutor(8) as pool:
        for r in pool.map(lambda k: one(a, k), jobs):
            all_rows.update(r)
    stats = Counter()
    bad = []
    for k, rep in product(keys, (0, 1)):
        before, after = [all_rows[f"{k}/{rep}/{m}"] for m in ("original", "coi")]
        require(
            before["model"] == after["model"] and before["order"] != after["order"],
            "pair",
        )
        for r in [before, after]:
            if r["result"] not in ("timeout", "error", a.spec[k]["expected"]):
                bad.append([k, rep, r["result"]])
        stats[before["result"] + "/" + after["result"]] += 1
    report = dict(
        queries=len(all_rows),
        pairs=stats,
        mismatches=bad,
        records=all_rows,
        source=sha(a.first / "summary.json"),
        solver=src["solver"],
    )
    p = a.out / "summary.json"
    if not a.audit:
        write(p, report)
    require(read(p) == report, "audit")
    print(stats, bad[:4])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("first", "out"):
        p.add_argument(k, type=Path)
    p.add_argument("--new-timings", action="store_true")
    p.add_argument("--pilot", action="store_true")
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
