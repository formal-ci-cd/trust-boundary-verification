"""Cross-check the public verify command on frozen, synthetic fixtures only."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from collections import Counter
import sys, json, os, subprocess, argparse
from experiment import read, digest, require, emit, check_solver, PIN
import named


def verify(b, model, d, kind, timeout, audit, depth=32):
    log = d / "verify.log"
    extra = ["--dynamic-reordering"] if kind == "ctl" else ["--safety-only", kind]
    if kind == "sat":
        extra.extend(["--sat-bound", str(depth)])
    cmd = [
        b,
        "verify",
        model.resolve(),
        "--timeout",
        str(timeout),
        "--log",
        "verify.log",
        *extra,
    ]
    if not audit:
        d.mkdir(parents=True)
        run = named.run_process(cmd, d, d / "answer.json", None, timeout + 25)
        emit(
            d / "record.json",
            dict(
                args=list(map(str, cmd)),
                base=digest(model),
                map=digest(model.with_suffix(".smv.map.json")),
                check=digest(log) if log.exists() else None,
                **run,
            ),
        )
    r = read(d / "record.json")
    require(
        r["args"] == list(map(str, cmd))
        and r["base"] == digest(model)
        and r["map"] == digest(model.with_suffix(".smv.map.json"))
        and r["log"] == digest(d / "answer.json")
        and r["check"] == (digest(log) if log.exists() else None),
        "verify artifacts",
    )
    data = (d / "answer.json").read_text()
    try:
        v = json.loads(data)
    except ValueError:
        v = {}
    status = v.get("status", "aborted")
    ok = (
        not r["timeout"]
        and not r["exit"]
        and v.get("exit_code") == 0
        and v.get("initial_states_nonempty") is True
    )
    ans = "unknown"
    if ok:
        body = log.read_text(errors="replace")
        if kind == "ctl":
            require(body.startswith("command: NuSMV -dynamic -ctt "), "ctl runner")
            if (
                status.startswith("completed-")
                and v["ctl_initial_states_nonempty"] is True
                and "No deadlock state exists" in body
            ):
                [value] = [
                    p["value"]
                    for p in v["properties"]
                    if p["expression"] == "AG !run_pair_placement"
                ]
                require(type(value) is bool, "ctl verdict")
                ans = "unreachable" if value else "reach"
        elif status == "completed-safety-only":
            require(
                v["mode"] == kind
                and v["property"] == "no_run_pair_placement"
                and v["expression"] == "AG !run_pair_placement"
                and v["totality_checked"] == False,
                "cli mode",
            )
            require(v["reachability"] in ("reachable", "unreachable"), "response")
            ans = "reach" if v["reachability"] == "reachable" else "unreachable"
            text = body.split("--- safety-only commands ---")[0]
            require(
                text.count("TBV_WINDOW_TARGET") == 1
                and text.count("TBV_WINDOW_INITIAL") == 1
                and text.count("TBV_WINDOW_DONE") == 1,
                "cli markers",
            )
    return dict(
        answer=ans,
        status=status,
        ms=r["elapsed_ms"],
        log=r["check"],
        rss=r["rss_bytes"],
    )


def main(a):
    check_solver()
    d = a.root
    b = a.binary.resolve()
    run = read(d / "base/run.json")
    data = read(d / "base/results.json")
    require(
        run["binary"] == digest(b)
        and digest(d / "matched.json") == run["plan"] == PIN
        and list(data) == run["keys"],
        "version",
    )
    keys = list(data)
    if a.sample:
        keys = keys[::32]
    folder = d / ("cli-" + a.kind + ("-sample" if a.sample else ""))
    if not a.audit:
        folder.mkdir()

    def task(k):
        model = d / "base" / k / "pair.smv"
        require(digest(model) == data[k]["model"], "original")
        r = verify(b, model, folder / k, a.kind, 90, a.audit)
        require(
            r["answer"] in ("unknown", data[k]["answers"]["place"]), "contradiction"
        )
        return r

    results = {}
    with ThreadPoolExecutor(a.workers) as pool:
        for n, (k, v) in enumerate(zip(keys, pool.map(task, keys), strict=True), 1):
            results[k] = v
            if n % 256 == 0:
                print(n, flush=True)
    emit(folder / "results.json", results)
    print(a.kind, Counter((v["status"], v["answer"]) for v in results.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("root", type=Path)
    p.add_argument("kind", choices=["ctl", "bdd", "sat"])
    p.add_argument("--workers", type=int, default=10)
    p.add_argument("--sample", action="store_true")
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
