"""Rebuild fixed long cases and check exactly the staged target at the recorded site."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import argparse, sys, time, threading, resource

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / f"v{n}") for n in [117, 93, 99, 113]]
from corpus import modify, read, emit, require, digest, sha
from longpr import design, build, check_solver
from predict import design99
from cli113 import one

BINARY = "3fd00b29887087f9ca370ec6d1695da2cea4422efb5469ca348bbc1553cefff8"


def material(family):
    if family == "two":
        for k, (f, r) in design():
            if r["n"] < 180 or r["mode"] != "any":
                continue
            opts = ["--step-limit", "254", "--trace-pr-placement", "stages"]
            if r["group"] != "cache":
                opts += ["--assume-upload-input"]
            external = r["group"] not in ("internal", "branch")
            expected = [
                external,
                external,
                r["group"] in ("external", "read"),
                r["group"] == "external",
            ]
            yield (
                k[:-4],
                f,
                opts,
                expected,
                [r["n"] + 2, 2] if r["pos"] == "source" else [2, r["n"] + 2],
            )
    else:
        for k, (f, r) in design99():
            i = r["index"]
            opts = [
                "--step-limit",
                "171",
                "--trace-pr-placement",
                "stages",
                "--assume-upload-input",
                "--trace-lineage",
                f"object_{i}:sample.txt",
                "--lineage-receipt",
                f"{2 + i}:{r['sizes'][i]}",
            ]
            stored = r["store"][i]
            placed = stored and r["take"][i]
            yield (
                k,
                f,
                opts,
                [True, stored, placed, placed],
                [2, 2, *[s + 2 for s in r["sizes"]]],
            )


def cohort(family):
    files = {}
    plan = {}
    for k, raw, opts, expected, lengths in material(family):
        f = modify(raw, "present")
        files[k] = f
        require(b"mkdir -p container" in f["source.yml"], "parent")
        plan[k] = dict(
            before={n: sha(v) for n, v in raw.items()},
            files={n: sha(v) for n, v in f.items()},
            options=opts,
            expected=["reach" if v else "unreachable" for v in expected],
            jobs=lengths,
        )
    require(len(files) == (36 if family == "two" else 96), "coverage")
    return files, plan


def run(a):
    check_solver()
    threading.stack_size(4 << 20)
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    b = a.binary.resolve()
    require(digest(b) == BINARY, "compiler")
    s = a.root
    f, plan = cohort(a.family)
    p = s / (a.family + ".json")
    if a.phase == "freeze":
        if a.family == "two":
            past = read(a.archive / "stage115/grid/cases.json")
            require(
                all(r["expected"] == past[k]["prior"] for k, r in plan.items()), "prior"
            )
        else:
            past = read(a.archive / "stage102/coi/rows.json")
            require(
                all(r["expected"] == past[k]["result"] for k, r in plan.items()),
                "prior",
            )
        for k, r in plan.items():
            prefix = (
                a.archive
                / ("stage115/grid" if a.family == "two" else "stage102/models")
                / k
            )
            require(
                all(digest(prefix / n) == v for n, v in r["before"].items()),
                "original files",
            )
        emit(p, plan)
        print(a.family, len(plan), digest(p))
        return
    require(digest(p) == a.pin and read(p) == plan, "pin")
    models = s / (a.family + "-models")
    d = s / (a.family + "-" + a.phase)
    if not a.audit:
        d.mkdir()
    archive = read(models / "rows.json") if a.phase == "check" else {}

    def trial(k):
        m = models / k
        r = plan[k]
        if a.phase == "models":
            meta = build(b, m, f[k], a.audit, r["options"])
            require(
                isinstance(meta, dict)
                and meta["primary_property"] == "no_pr_placement",
                "map",
            )
            require([len(j["steps"]) for j in meta["ir"]["jobs"]] == r["jobs"], "steps")
            require(
                not any(
                    g["code"] == "shell-contract" for g in meta["ir"]["diagnostics"]
                ),
                "shell",
            )
            return dict(
                model=digest(m / "pair.smv"), mapping=digest(m / "pair.smv.map.json")
            )
        outcome = one(
            b, m, d / k, archive[k], 10800 if a.family == "two" else 3000, a.audit
        )
        return dict(**outcome, match=outcome["answer"] == r["expected"])

    results = {}
    with ThreadPoolExecutor(a.workers) as pool:
        futures = {
            pool.submit(trial, k): k
            for k in sorted(plan, key=lambda k: -sum(plan[k]["jobs"]))
        }
        for i, future in enumerate(as_completed(futures), 1):
            k = futures[future]
            results[k] = future.result()
            if a.phase == "check":
                print(
                    time.strftime("%X"),
                    i,
                    k,
                    results[k]["status"],
                    results[k]["match"],
                    flush=True,
                )
    emit(d / "rows.json", results)
    print(a.family, len(results), Counter(r.get("match") for r in results.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for n in ("binary", "archive", "root"):
        p.add_argument(n, type=Path)
    p.add_argument("family", choices=["two", "four"])
    p.add_argument("phase", choices=["freeze", "models", "check"])
    p.add_argument("--audit", action="store_true")
    p.add_argument("--pin")
    p.add_argument("--workers", type=int, default=12)
    run(p.parse_args())
