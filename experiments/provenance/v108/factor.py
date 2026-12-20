"""Compare a single CTL and an invariant query on identical archived models."""

from pathlib import Path
from itertools import product
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import sys, resource, threading, re, time, argparse

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v107"))
from phases import read, emit, digest, require, check_solver, design99, named


def probe(a, m, k, order, kind, pin):
    require(
        digest(m) == pin["model"]
        and digest(m.with_suffix(".smv.map.json")) == pin["mapping"],
        "SMV",
    )
    ops = {"load": "read_model -i " + str(m.resolve()), "go": "go"}
    if order == "late":
        ops["sift"] = "dynamic_var_ordering -e sift"
    ops["target"] = (
        'check_ctlspec -p "AG !pr_placement"'
        if kind == "ctl"
        else 'check_invar -s backward -p "!pr_placement"'
    )
    cmd = ["NuSMV"] + (["-dynamic"] if order == "early" else []) + ["-int"]
    recipe = (
        "".join(f"echo START108_{n}\n{v}\necho END108_{n}\n" for n, v in ops.items())
        + "quit -x\n"
    )
    out = a.root / f"{k}-{order}-{kind}"
    log = out / "solver.log"
    script = out / "solver.cmd"
    if not a.audit:
        out.mkdir()
        script.write_text(recipe)
        row = named.run_process(cmd, out, log, script, 1200)
        emit(
            out / "record.json",
            dict(args=cmd, recipe=digest(script), smv=digest(m), **row),
        )
    rec = read(out / "record.json")
    require(
        digest(m) == rec["smv"]
        and digest(log) == rec["log"]
        and rec["args"] == cmd
        and script.read_text() == recipe
        and rec["recipe"] == digest(script),
        "record",
    )
    text = log.read_text(errors="replace")
    marks = re.findall(r"(?:START|END)108_\w+", text)
    sequence = [t + "108_" + n for n in ops for t in ("START", "END")]
    require(sequence[: len(marks)] == marks, "phase")
    pattern = (
        r"-- specification AG !pr_placement"
        if kind == "ctl"
        else r"-- invariant !pr_placement"
    )
    values = re.findall("^" + pattern + r"\s+is (true|false)\s*$", text, re.M)
    status = "unknown"
    if (
        not rec["timeout"]
        and not rec["exit"]
        and marks == sequence
        and len(values) == 1
        and not re.search(
            r"(?im)\b(?:unknown command|syntax error|fatal|type error|aborting|undefined)\b",
            text,
        )
    ):
        status = "unreachable" if values[0] == "true" else "reach"
    return dict(
        answer=status,
        timeout=rec["timeout"],
        last=marks[-1] if marks else "none",
        ms=rec["elapsed_ms"],
        log=rec["log"],
    )


def main(a):
    check_solver()
    threading.stack_size(4 << 20)
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    archive = a.source / "models/rows.json"
    require(
        digest(archive)
        == "57b39d94f7faa55c904fe0662c6fa82b3d27adfad0b9907bd3c423e7af029a84",
        "archive",
    )
    if not a.audit:
        a.root.mkdir()
    models = read(archive)
    keys = [k for k, (f, r) in design99() if len(set(r["store"] + r["take"])) == 1]
    require(len(keys) == 12, "sample")
    keys.sort(key=lambda k: -(a.source / "models" / k / "pair.smv").stat().st_size)
    rows = {}
    with ThreadPoolExecutor(36) as pool:
        tasks = {
            pool.submit(
                probe, a, a.source / "models" / k / "pair.smv", k, o, m, models[k]
            ): f"{k}-{o}-{m}"
            for k, o, m in product(keys, ("early", "late"), ("ctl", "backward"))
        }
        for f in as_completed(tasks):
            rows[tasks[f]] = f.result()
            print(time.strftime("%X"), tasks[f], rows[tasks[f]]["answer"], flush=True)
    emit(a.root / "rows.json", rows)
    print(Counter((k[5:], v["answer"]) for k, v in rows.items()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("source", type=Path)
    p.add_argument("root", type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
