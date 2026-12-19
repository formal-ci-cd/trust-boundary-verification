"""Extend only timed-out standard checks. Keep their original status and logs."""

import argparse
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from check import digest, read, require, write


def retry(a, key, row):
    d = a.dest / key
    model = a.cases / key / "model.smv"
    require(
        digest(model) == row["model"]
        and row["standard"]["log"] == digest(a.previous / key / "standard/solver.log"),
        "drift",
    )
    require(row["standard"]["status"] == "timeout", "subset")
    if not a.audit:
        d.mkdir()
        with (d / "answer.json").open("xb") as out, (d / "stderr").open("xb") as err:
            p = subprocess.run(
                [
                    a.binary.resolve(),
                    "verify",
                    model.resolve(),
                    "--log",
                    "solver.log",
                    "--timeout",
                    str(a.limit),
                ],
                stdout=out,
                stderr=err,
                cwd=d,
                timeout=a.limit + 30,
                check=False,
            )
        write(d / "exit.json", p.returncode)
    result = read(d / "answer.json")
    code = read(d / "exit.json")
    status = result["status"]
    value = "unknown"
    if status.startswith("completed-"):
        require(code == 0 and result["initial_states_nonempty"] is True, "completion")
        [v] = [
            p["value"]
            for p in result["properties"]
            if p["expression"] == "AG !l2_target"
        ]
        value = "unreachable" if v else "reachable"
        require(
            value == row["expected"] == row["sat"]["answer"] == row["bdd"]["answer"],
            "disagreement",
        )
    else:
        require(
            code and status == "timeout" and result["seconds"] >= a.limit - 0.02,
            "incomplete",
        )
    print(key, status, result["seconds"], flush=True)
    return dict(
        answer=value,
        status=status,
        seconds=result["seconds"],
        model=digest(model),
        log=digest(d / "solver.log"),
    )


def main(a):
    data = read(a.previous / "rows.json")
    original = read(a.previous / "summary.json")
    require(
        len(data) == 128
        and original["binary"] == digest(a.binary)
        and original["limit"] < a.limit,
        "input",
    )
    keys = [k for k, r in data.items() if r["standard"]["status"] == "timeout"]
    require(len(keys) == original["standard"]["statuses"]["timeout"], "count")
    if not a.audit:
        a.dest.mkdir()
    with ThreadPoolExecutor(8) as pool:
        answers = dict(
            zip(keys, pool.map(lambda k: retry(a, k, data[k]), keys), strict=True)
        )
    summary = dict(
        limit=a.limit, initial=digest(a.previous / "summary.json"), records=answers
    )
    if not a.audit:
        write(a.dest / "summary.json", summary)
    require(summary == read(a.dest / "summary.json"), "audit")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "cases", "previous", "dest"):
        p.add_argument(k, type=Path)
    p.add_argument("--limit", type=int, default=5400)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
