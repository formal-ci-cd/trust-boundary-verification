"""Retry the two timed-out synthetic models with all CTL and -ctt preserved."""

import argparse
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from check import digest, read, require, write


def run(a, k):
    d = a.dest / k
    model = a.cases / k / "model.smv"
    old = read(a.prior / "summary.json")["records"][k]
    require(old["status"] == "timeout" and digest(model) == old["model"], "selection")
    if not a.audit:
        d.mkdir()
        cmd = [
            a.binary.resolve(),
            "verify",
            model.resolve(),
            "--log",
            "solver.log",
            "--timeout",
            "1500",
            "--dynamic-reordering",
        ]
        with (d / "answer.json").open("xb") as out, (d / "stderr").open("xb") as err:
            proc = subprocess.run(
                cmd, cwd=d, stdout=out, stderr=err, timeout=1540, check=False
            )
        write(d / "exit.json", proc.returncode)
    answer = read(d / "answer.json")
    raw = (d / "solver.log").read_text()
    require(raw.startswith("command: NuSMV -dynamic -ctt "), "command")
    value = "unknown"
    if answer["status"].startswith("completed-"):
        require(
            read(d / "exit.json") == 0
            and answer["initial_states_nonempty"]
            and "No deadlock state exists" in raw,
            "complete",
        )
        [v] = [
            p["value"]
            for p in answer["properties"]
            if p["expression"] == "AG !l2_target"
        ]
        require(v, "expected negative")
        value = "unreachable"
    else:
        require(read(d / "exit.json") != 0 and answer["status"] == "timeout", "error")
    item = dict(
        seconds=answer["seconds"],
        status=answer["status"],
        initial=answer["initial_states_nonempty"],
        totality_confirmed="No deadlock state exists" in raw,
        property_count=len(answer["properties"]),
        answer=value,
        log=digest(d / "solver.log"),
        model=digest(model),
    )
    print(k, item, flush=True)
    return item


def main(a):
    if not a.audit:
        a.dest.mkdir()
    keys = ("1111100", "1111101")
    with ThreadPoolExecutor(2) as pool:
        results = dict(zip(keys, pool.map(lambda k: run(a, k), keys), strict=True))
    record = dict(binary=digest(a.binary), limit=1500, results=results)
    if not a.audit:
        write(a.dest / "summary.json", record)
    require(read(a.dest / "summary.json") == record, "replay")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "cases", "prior", "dest"):
        p.add_argument(k, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
