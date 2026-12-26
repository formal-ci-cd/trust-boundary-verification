"""Selective CTL on unchanged models with all independent helpers retained."""

import re
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / v) for v in ("v489", "v479")]
from lift489 import NAMES, TOOLS, encode, read, require, run_process, sha
from time479 import names, restore

CHOICE = set(NAMES) | {n for j in range(4) for n in names(f"object_{j}")}
LIMIT = 34200


def target(g):
    prior = read((V / "v489" / f"{g}.json").read_bytes())
    require(prior["tools"] == TOOLS and len(CHOICE) == 83, "program")
    return {
        k: (r, prior["compact"][r["tag"]]["answers"])
        for k, r in prior["full"].items()
        if g == "pilot" or int(k[:2]) >= 56
    }


def one(d, source, b, ref, audit):
    if not audit:
        d.mkdir()
    for file, n in [("pair.smv", "model"), ("pair.smv.map.json", "mapping")]:
        data = (source / file).read_bytes()
        require(sha(data) == ref[n], n)
        if not audit:
            (d / file).write_bytes(data)
        require((d / file).read_bytes() == data, n)
    m = read(data)
    selected = {n: m["properties"][n] for n in sorted(CHOICE)}
    cmd = [
        str(b),
        "verify",
        "pair.smv",
        "--answers-only",
        "--job-order",
        "--monolithic",
        "--large-bdd-tables",
        "--timeout",
        str(LIMIT),
        "--log",
        "solver.log",
        *[z for n in selected for z in ("--property", n)],
    ]
    log = d / "call.log"
    clock = d / "clock.json"
    if not audit:
        with clock.open("xb") as out:
            out.write(encode([cmd, run_process(cmd, d, log, limit=LIMIT + 120)]))
    args, obs = read(clock.read_bytes())
    require(args == cmd and obs["log"] == sha(log.read_bytes()), d.name)
    solver = (d / "solver.log").read_bytes()
    obs.update(model=ref["model"], mapping=ref["mapping"], solver=sha(solver))
    if obs["exit"] or obs["timeout"]:
        obs["unknown"] = (
            "timeout"
            if obs["timeout"] or b'"status": "timeout"' in log.read_bytes()
            else "exit"
        )
        return obs
    r = read(log.read_bytes())
    require(
        r["status"] == "completed-with-unknown-coverage"
        and r["selected_properties"] == selected
        and r["initial_states_nonempty"]
        is r["ctl_initial_states_nonempty"]
        is r["answers_only"]
        is True
        and not r["witnesses"],
        d.name,
    )
    require(
        b"No deadlock state exists" in solver
        and solver.count(b"TBV_BDD_CHECKS_FINISHED") == 1,
        d.name,
    )
    [order] = re.findall(rb"(?m)^job_order_sha256: ([a-f0-9]{64})$", solver)
    values = {p["expression"]: p["value"] for p in r["properties"]}
    require(
        len(values) == len(r["properties"]) == 83
        and all(type(v) is bool for v in values.values()),
        d.name,
    )
    obs.update(order=order.decode(), truth={n: values[e] for n, e in selected.items()})
    return obs


def check(doc, g):
    cohort = target(g)
    require(doc["tools"] == TOOLS and doc["rows"].keys() == cohort.keys(), g)
    tally = Counter()
    initial = {
        k: r["order"]
        for part in ("pilot", "rest")
        for k, r in read((V / f"v478/{part}.json").read_bytes())["rows"].items()
    }
    earlier = read((V / "v459/pilot.json").read_bytes())
    for k, r in earlier["rows"].items():
        if k in initial:
            require(initial[k] == r["order"], k)
        initial[k] = r["order"]
    for k, r in doc["rows"].items():
        origin, ref = cohort[k]
        require(
            all(r[n] == origin[n] for n in ("model", "mapping"))
            and r["elapsed_ms"] > 0
            and r["rss_bytes"] > 0,
            k,
        )
        if "unknown" in r:
            require("truth" not in r and (r["exit"] or r["timeout"]), k)
            tally[r["unknown"]] += 1
            continue
        t = r["truth"]
        require(
            t.keys() == CHOICE
            and not r["exit"]
            and not r["timeout"]
            and r["order"] == initial[k],
            k,
        )
        answers = {**t, **restore(t)}
        require(
            len(answers) == len(ref) == 131
            and all(answers[n] is (not x) for n, x in ref.items()),
            k,
        )
        if g == "pilot":
            old = earlier["rows"][k]
            require(all(old["answers"][n] is not v for n, v in answers.items()), k)
        tally.update(complete=1, direct=83, derived=48)
    print(g, tally, flush=True)
    return tally


def run(work, src, b, g, audit):
    resource.setrlimit(resource.RLIMIT_AS, (8 << 30, 8 << 30))

    def tools():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    require(tools() == TOOLS and g in ("pilot", "rest"), "tools")
    if g == "rest":
        require(
            check(read((work / "pilot/results.json").read_bytes()), "pilot")["complete"]
            == 8,
            "pilot",
        )
    stage = work / g
    if not audit:
        stage.mkdir()
    records = {}
    with ThreadPoolExecutor(12) as pool:
        tasks = {
            pool.submit(one, stage / k, src / g / k, b, ref, audit): k
            for k, (ref, _) in target(g).items()
        }
        for task in as_completed(tasks):
            k = tasks[task]
            r = records[k] = task.result()
            print(
                k, r.get("unknown", "ok"), r["elapsed_ms"], r["rss_bytes"], flush=True
            )
    result = {"tools": tools(), "rows": records}
    path = stage / "results.json"
    if not audit:
        with path.open("xb") as out:
            out.write(encode(result))
    require(read(path.read_bytes()) == result, "evidence")
    check(result, g)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for g in ("pilot", "rest"):
            check(read((D / f"{g}.json").read_bytes()), g)
    else:
        work, src, b, g, *flags = sys.argv[1:]
        require(flags in ([], ["--audit"]), "flags")
        run(Path(work), Path(src), Path(b).resolve(), g, bool(flags))
