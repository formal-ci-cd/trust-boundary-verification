"""Paired CLI checks, restricted to the exact frozen synthetic inputs of v44."""

import argparse
import json
import statistics
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v44"))
from pairs import digest, read, require, write, design


def run(a, key):
    src = a.cases / key
    input = src / "model.smv"
    plan = design([bool(int(x)) for x in key])
    require((src / "input.yml").read_text() == plan["text"], "source")
    m = read(src / "model.smv.map.json")
    require(
        m["primary_property"] == "no_l2_target"
        and m["properties"]["no_l2_target"] == "AG !l2_target",
        "query",
    )
    require(digest(input) == a.records[key]["sha"], "model")
    expected = {"reach": "reachable", "unreachable": "unreachable"}[
        plan["expected"]["derived"]
    ]
    require(
        all(
            x["derived"] == plan["expected"]["derived"]
            for x in a.records[key]["answers"].values()
        ),
        "prior",
    )
    answer = {"model": digest(input), "expected": expected}
    for mode in (
        ["bdd", "sat", "standard"] if int(key, 2) % 2 else ["standard", "sat", "bdd"]
    ):
        d = a.dest / key / mode
        cmd = [
            a.binary.resolve(),
            "verify",
            input.resolve(),
            "--log",
            "solver.log",
            "--timeout",
            str(a.limit),
        ]
        if mode != "standard":
            cmd += ["--safety-only", mode]
        if not a.audit:
            d.mkdir(parents=True)
            with (
                (d / "answer.json").open("xb") as out,
                (d / "stderr").open("xb") as err,
            ):
                proc = subprocess.run(
                    cmd,
                    cwd=d,
                    stdout=out,
                    stderr=err,
                    timeout=a.limit + 30,
                    check=False,
                )
            write(d / "exit.json", proc.returncode)
        result = read(d / "answer.json")
        status = result["status"]
        ok = status.startswith("completed-")
        require((read(d / "exit.json") == 0) == ok, "exit")
        value = "unknown"
        if ok:
            require(result["initial_states_nonempty"] is True, "initial")
            if mode == "standard":
                [v] = [
                    p["value"]
                    for p in result["properties"]
                    if p["expression"] == "AG !l2_target"
                ]
                value = "unreachable" if v else "reachable"
            else:
                require(
                    result["mode"] == mode
                    and result["totality_checked"] is False
                    and result["expression"] == "AG !l2_target",
                    "mode",
                )
                value = result["reachability"]
        answer[mode] = {
            "answer": value,
            "status": status,
            "seconds": result["seconds"],
            "log": digest(d / "solver.log"),
        }
        if not a.audit:
            print(key, mode, status, value, flush=True)
    return answer


def main(a):
    require(
        digest(a.cases / "plan.json") == read(V / "v44/pairs.json")["plan"], "v44 cases"
    )
    a.records = read(a.cases / "records.json")
    require(
        len(a.records) == 128 and all(f"{i:07b}" in a.records for i in range(128)),
        "128 keys",
    )
    if not a.audit:
        a.dest.mkdir()
    with ThreadPoolExecutor(8) as pool:
        data = dict(
            zip(
                sorted(a.records),
                pool.map(lambda k: run(a, k), sorted(a.records)),
                strict=True,
            )
        )
    summary = {"binary": digest(a.binary), "limit": a.limit}
    for mode in ("standard", "sat", "bdd"):
        allrows = [r[mode] for r in data.values()]
        done = [r["seconds"] for r in allrows if r["answer"] != "unknown"]
        summary[mode] = {
            "statuses": Counter(r["status"] for r in allrows),
            "answers": Counter(r["answer"] for r in allrows),
            "differences": [
                k
                for k, r in data.items()
                if r[mode]["answer"] not in ("unknown", r["expected"])
            ],
            "completed_median_s": statistics.median(done) if done else None,
            "completed_max_s": max(done, default=None),
        }
    if not a.audit:
        write(a.dest / "rows.json", data)
        write(a.dest / "summary.json", summary)
    require(
        data == read(a.dest / "rows.json") and summary == read(a.dest / "summary.json"),
        "results",
    )
    print(summary)
    require(
        not any(summary[k]["differences"] for k in ("standard", "sat", "bdd")),
        "mismatch",
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "cases", "dest"):
        p.add_argument(k, type=Path)
    p.add_argument("--limit", type=int, default=180)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
