"""Retry all and only timed-out full checks at 4800 s. No observation is overwritten."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import resource
import shutil
import all68 as base
from all68 import MEM, V, require, read, write, sha


def main(a):
    resource.setrlimit(resource.RLIMIT_AS, (MEM, MEM))
    a.first = read(V / "v60/xeon-first.json")
    a.retry = read(V / "v60/xeon-hour.json")
    old = read(a.initial / "summary.json")
    require(
        a.retry["prior"] == old["source"] == sha(V / "v60/xeon-first.json")
        and old["binary"] == sha(a.binary) == read(a.models / "summary.json")["binary"]
        and old["solver"] == sha(Path(shutil.which("NuSMV")))
        and old["limit"] == 1500
        and len(old["rows"]) == 52
        and not old["mismatches"],
        "identity",
    )
    todo = [k for k, r in old["rows"].items() if r["status"] == "timeout"]
    require(len(todo) == 16, "timed out models")
    if not a.audit:
        a.out.mkdir()
    base.LIMIT = 4800
    with ThreadPoolExecutor(16) as pool:
        rows = dict(pool.map(lambda k: base.trial(a, k), todo))
    for k, r in rows.items():
        cmd = read(a.initial / k / "execution.json")["args"]
        require(
            cmd[:-1] + ["4800"] == read(a.out / k / "execution.json")["args"]
            and r["expected"] == old["rows"][k]["expected"],
            "options",
        )
    cumulative = {**old["rows"], **rows}
    result = dict(
        prior=sha(a.initial / "summary.json"),
        limit=base.LIMIT,
        rows=rows,
        counts=Counter(r["status"] for r in rows.values()),
        combined=Counter(r["status"] for r in cumulative.values()),
        answers=Counter(r["got"] for r in cumulative.values()),
        mismatches=[
            k
            for k, r in cumulative.items()
            if r["got"] not in ("unknown", r["expected"])
        ],
        ctl=sum(r["planned"] for r in cumulative.values() if r["got"] != "unknown"),
    )
    p = a.out / "summary.json"
    if not a.audit:
        write(p, result)
    require(read(p) == result, "recount")
    print(result["combined"], result["mismatches"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "models", "initial", "out"):
        p.add_argument(k, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
