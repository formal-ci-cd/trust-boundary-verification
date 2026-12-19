"""Extend only primary or prerequisite timeouts, keeping the paired original intact."""

import argparse
import resource
import shutil
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from distance import (
    MEM,
    read,
    sha,
    require,
    write,
    named,
    assess,
    recipes,
    timing,
    direct,
)

TIME = 3600


def one(a, task):
    key, mode = task
    row = a.prior["records"][key]
    n = row["n"]
    d = a.out / key
    src = a.first / key
    model = d / "model.smv"
    require(
        sha(model) == row["model"] and sha(d / "model.smv.map.json") == row["mapping"],
        "different model",
    )
    if mode != "control":
        old = read(src / mode / "run.json")["arguments"]
        new = direct(a, d, mode, n, TIME)
        args = read(d / mode / "run.json")["arguments"]
        require(
            old[2:5] == args[2:5]
            and old[6:] == args[6:]
            and old[5] == "300"
            and args[5] == str(TIME)
            and old[0] == args[0] == "verify",
            "different command",
        )
        require(new["answer"] in ("unknown", row["expected"]), "different answer")
    else:
        dest = d / mode
        orig = src / mode
        r = read(orig / "row.json")
        if not a.audit:
            dest.mkdir()
            write(
                dest / "row.json",
                named.check(
                    dest,
                    model,
                    {"initial": "TRUE", "joint": r["terms"]["joint"]},
                    "sat",
                    max(40, n + 16),
                    TIME,
                    True,
                ),
            )
        for k in ("commands", "q.smv"):
            require(sha(dest / k) == sha(orig / k), "different stream")
        recipes.parse(
            (dest / "commands").read_text(), r["terms"].keys(), max(40, n + 16), True
        )
        t = read(dest / "row.json")
        answer = assess.verify_direct(dest, model, r["terms"], True)
        new = dict(
            **timing(t),
            answer="unknown" if t["timeout"] or t["exit"] else answer["joint"],
            log=t["log"],
        )
    if not a.audit:
        print(key, mode, new["answer"], flush=True)
    return new


def main(a):
    resource.setrlimit(resource.RLIMIT_AS, (MEM, MEM))
    a.prior = read(a.first / "summary.json")
    require(
        a.prior["binary"] == sha(a.binary)
        and a.prior["solver"] == sha(Path(shutil.which("NuSMV")))
        and a.prior["limit"] == 300
        and len(a.prior["records"]) == 52,
        "first pass",
    )
    todo = []
    if not a.audit:
        a.out.mkdir()
    for k, r in a.prior["records"].items():
        if "model" not in r:
            continue
        for mode in ("control", "deep", "bdd"):
            x = r[mode]
            if x.get("status") == "timeout" or x["timeout"]:
                todo.append((k, mode))
        if not a.audit and any(a1 == k for a1, _ in todo):
            (a.out / k).mkdir()
            for name in ("model.smv", "model.smv.map.json"):
                shutil.copyfile(a.first / k / name, a.out / k / name)
    with ThreadPoolExecutor(8) as pool:
        results = dict(
            zip(
                ["/".join(t) for t in todo],
                pool.map(lambda t: one(a, t), todo),
                strict=True,
            )
        )
    result = dict(
        limit=TIME,
        prior=sha(a.first / "summary.json"),
        rows=results,
        counts=Counter(t["answer"] for t in results.values()),
    )
    p = a.out / "summary.json"
    if not a.audit:
        write(p, result)
    require(read(p) == result, "audit")
    print(result["counts"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for n in ("binary", "first", "out"):
        p.add_argument(n, type=Path)
    p.add_argument("--audit", action="store_true")
    a = p.parse_args()
    a.binary = a.binary.resolve()
    main(a)
