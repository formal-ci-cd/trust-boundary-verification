"""Check all returned CTL formulas, including multiplicity, against prior completed runs."""

import argparse
import subprocess
import statistics
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from check import read, write, require, digest


def checks(result):
    require(
        result["status"].startswith("completed-")
        and result["initial_states_nonempty"] is True,
        "initial",
    )
    return sorted((p["expression"], p["value"]) for p in result["properties"])


def one(a, k):
    r = a.old[k]
    model = a.cases / k / "model.smv"
    require(digest(model) == r["model"], "source")
    folder = (
        (a.previous / k / "standard")
        if r["standard"]["answer"] != "unknown"
        else a.retry / k
    )
    reference = read(folder / "answer.json")
    same = reference["status"] != "timeout"
    if not same:
        require(k in ("1111100", "1111101"), "residual")
        reference = read(a.extended / k / "answer.json")
    row = {"standard_available": same}
    for mode in ("dynamic", "sat", "bdd"):
        d = a.out / k / mode
        args = (
            ["--dynamic-reordering"] if mode == "dynamic" else ["--safety-only", mode]
        )
        if not a.audit:
            d.mkdir(parents=True)
            with (
                (d / "answer.json").open("xb") as output,
                (d / "stderr").open("xb") as err,
            ):
                p = subprocess.run(
                    [
                        a.binary.resolve(),
                        "verify",
                        model.resolve(),
                        "--timeout",
                        "180",
                        "--log",
                        "solver.log",
                        *args,
                    ],
                    cwd=d,
                    stdout=output,
                    stderr=err,
                    timeout=215,
                    check=False,
                )
            write(d / "exit.json", p.returncode)
        result = read(d / "answer.json")
        require(
            read(d / "exit.json") == 0
            and result["status"].startswith("completed-")
            and result["initial_states_nonempty"] is True,
            "completion " + k,
        )
        if mode == "dynamic":
            require(checks(result) == checks(reference), "different properties " + k)
            require(
                (d / "solver.log")
                .read_text()
                .startswith("command: NuSMV -dynamic -ctt "),
                "dynamic",
            )
            row["count"] = len(checks(result))
            [v] = [v for e, v in checks(result) if e == "AG !l2_target"]
            value = "unreachable" if v else "reachable"
        else:
            require(
                result["totality_checked"] is False
                and result["expression"] == "AG !l2_target",
                "mode",
            )
            value = result["reachability"]
        require(
            value == r["expected"] == r["sat"]["answer"] == r["bdd"]["answer"],
            "mismatch",
        )
        row[mode] = result["seconds"]
        row[mode + "_log"] = digest(d / "solver.log")
        row["answer"] = value
    return row


def main(a):
    a.old = read(a.previous / "rows.json")
    require(len(a.old) == 128, "scope")
    if not a.audit:
        a.out.mkdir()
    with ThreadPoolExecutor(8) as pool:
        data = dict(
            zip(
                sorted(a.old), pool.map(lambda x: one(a, x), sorted(a.old)), strict=True
            )
        )
    comparable = [r for r in data.values() if r["standard_available"]]
    summary = dict(
        binary=digest(a.binary),
        models=len(data),
        ctl=sum(r["count"] for r in data.values()),
        prior_complete=len(comparable),
        prior_ctl=sum(r["count"] for r in comparable),
        reachable=sum(r["answer"] == "reachable" for r in data.values()),
    )
    for mode in ("dynamic", "sat", "bdd"):
        t = [r[mode] for r in data.values()]
        summary[mode] = {"max_s": max(t), "median_s": statistics.median(t)}
    if not a.audit:
        write(a.out / "rows.json", data)
        write(a.out / "summary.json", summary)
    require(
        read(a.out / "rows.json") == data and read(a.out / "summary.json") == summary,
        "audit",
    )
    print(summary)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "cases", "previous", "retry", "extended", "out"):
        p.add_argument(k, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
