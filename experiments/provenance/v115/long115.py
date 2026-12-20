"""Longest three levels of the existing two-job fixtures, one process per set of stages."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import sys, argparse, resource, threading, time

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v93"), str(V / "v113")]
from longpr import design, read, digest, require, emit, build, check_solver
from cli113 import one


def main(a):
    check_solver()
    threading.stack_size(4 << 20)
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    b = a.binary.resolve()
    s = a.source
    fixed = dict(design())
    require(
        digest(b) == "cd8538269eb299ba6f36e4cc26bf6f30ce420c96a9294fd21514ec647bf01119"
        and digest(s / "plan.json")
        == "424c724eb5f45fa9a4787d189c8812b3a9451b14936e585bd10eee67c183d8bf"
        and {k: r for k, (f, r) in fixed.items()} == read(s / "plan.json"),
        "pins",
    )
    require(
        digest(s / "bdd/rows.json")
        == "778957e06541040344319851d4fab58270533d1f1a3c81c61b55bc993b0c6ad1",
        "previous",
    )
    old = read(s / "bdd/rows.json")
    cases = {}
    for k, (data, r) in fixed.items():
        if r["n"] < 180 or r["mode"] != "any":
            continue
        context = "unreachable" if r["group"] in ("internal", "branch") else "reach"
        key = k.removesuffix("-any")
        second = key + "-contents-write"
        require(
            data == fixed[second][0]
            and all((s / "models" / k / n).read_bytes() == v for n, v in data.items()),
            "files",
        )
        cases[key] = dict(
            context=context,
            prior=[context, context, old[k]["answer"], old[second]["answer"]],
            assumed=r["group"] != "cache",
        )
    require(len(cases) == 36, "long levels")
    d = a.root
    if not a.audit:
        d.mkdir()
    emit(d / "cases.json", cases)

    def work(key):
        target = d / key
        options = ["--step-limit", "254", "--trace-pr-placement", "stages"]
        if cases[key]["assumed"]:
            options.append("--assume-upload-input")
        meta = build(b, target, fixed[key + "-any"][0], a.audit, options)
        require(
            isinstance(meta, dict) and meta["primary_property"] == "no_pr_placement",
            "compile",
        )
        if cases[key]["assumed"]:
            require(meta["upload_presence"][0]["assumed"], "assumption")
        row = dict(
            model=digest(target / "pair.smv"),
            mapping=digest(target / "pair.smv.map.json"),
        )
        result = one(b, target, target / "check", row, 3000, a.audit)
        return dict(**row, **result, match=cases[key]["prior"] == result["answer"])

    rows = {}
    with ThreadPoolExecutor(36) as pool:
        tasks = {pool.submit(work, k): k for k in cases}
        for f in as_completed(tasks):
            k = tasks[f]
            rows[k] = f.result()
            print(
                time.strftime("%X"), k, rows[k]["status"], rows[k]["match"], flush=True
            )
    emit(d / "rows.json", rows)
    print(Counter((r["match"], r["status"]) for r in rows.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "source", "root"):
        p.add_argument(k, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
