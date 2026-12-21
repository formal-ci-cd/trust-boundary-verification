"""Full CTL and four backward invariants on the repaired synthetic inputs only."""

from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import sys, threading, resource, time, argparse

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v117"), str(V / "v113")]
from corpus import cases, require, digest, emit, read, BUILD, NAMES
from stages import build, verify, extract, check_solver
from cli113 import one

PINS = dict(
    present="c09348165d896e05ea8e999cd3cf139a99de226b9cfb59aff5747d3a546f3c09",
    absent="e1aba6bb45781e2cec87dba03679d0a80d53e58a3f38e7a012252d5043ba2e17",
    literal="a66db9228d5ed3fea40e11a7d099d3717674cba53246d6f8769deb040b5b338c",
    no_literal="b0bcb7db7a46b76a8c28391d349d5a25bf0d8fbbc469be2d9425be0c0bc643ec",
)


def inputs(source, mode):
    path = source / mode / "cases.json"
    require(digest(path) == PINS[mode], "frozen")
    archive = read(path)
    spec = {}
    data = {}
    for k, f, r in cases(mode):
        require({n: v for n, v in archive[k].items() if n != "issues"} == r, "material")
        require(
            not {"missing_parent", "missing_makefile"} & set(archive[k]["issues"]),
            "setup",
        )
        if mode == "no_literal":
            r["expected"] = [r["expected"][0]] + ["unreachable"] * 3
        data[k] = f
        spec[k] = r
    require(spec.keys() == archive.keys(), "membership")
    return data, spec


def trial(b, d, f, r, audit):
    meta = build(b, d, f, audit, [*r["opts"], "--trace-pr-placement", "stages"])
    if not isinstance(meta, dict):
        return dict(status="not_compiled", reason=meta)
    p = d / "pair.smv"
    ids = dict(model=digest(p), mapping=digest(p.with_suffix(".smv.map.json")))
    require(meta["primary_property"] == "no_pr_placement", "primary")
    ctl = verify(b, p, d / "ctl", "ctl", 200, audit)
    full = (
        extract(read(d / "ctl/answer.json"))
        if ctl["answer"] != "unknown"
        else ["unknown"] * 4
    )
    fast = one(b, d, d / "bdd", ids, 120, audit)
    codes = sorted(set(m["code"] for m in meta["ir"]["diagnostics"]))
    status = (
        "match"
        if full == fast["answer"] == r["expected"]
        else "unknown"
        if "unknown" in full + fast["answer"]
        else "difference"
    )
    return dict(**ids, status=status, ctl=ctl, full=full, fast=fast, diagnostics=codes)


def main(a):
    check_solver()
    threading.stack_size(4 << 20)
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    b = a.binary.resolve()
    require(digest(b) == BUILD, "build")
    data, plan = inputs(a.source, a.mode)
    root = a.root
    if a.freeze:
        emit(root / (a.mode + ".json"), plan)
        print(a.mode, len(plan), digest(root / (a.mode + ".json")))
        return
    require(
        digest(root / (a.mode + ".json")) == a.pin
        and plan == read(root / (a.mode + ".json")),
        "fixed",
    )
    keys = list(plan)
    if a.small:
        keys = list(
            {
                (k[0], r["opaque"], tuple(r["expected"])): k for k, r in plan.items()
            }.values()
        )
    out = root / (("pilot-" if a.small else "") + a.mode)
    if not a.audit:
        out.mkdir()
    got = {}
    with ThreadPoolExecutor(a.workers) as pool:
        jobs = {
            pool.submit(trial, b, out / k, data[k], plan[k], a.audit): k for k in keys
        }
        for i, f in enumerate(as_completed(jobs), 1):
            got[jobs[f]] = f.result()
            if i % 128 == 0:
                print(
                    time.strftime("%X"),
                    i,
                    Counter(r["status"] for r in got.values()),
                    flush=True,
                )
    emit(out / "rows.json", got)
    print(a.mode, len(got), Counter(r["status"] for r in got.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "source", "root"):
        p.add_argument(k, type=Path)
    p.add_argument("mode", choices=list(PINS))
    for k in ("freeze", "small", "audit"):
        p.add_argument("--" + k, action="store_true")
    p.add_argument("--pin")
    p.add_argument("--workers", type=int, default=16)
    main(p.parse_args())
