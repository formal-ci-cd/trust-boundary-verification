"""Adjudicate only the frozen fixture family."""

from upstream import V, files, design, sha
from experiment import read, require, build, emit, digest, check_solver, solve
from cli import verify
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import argparse

PIN = "89d4a56744e59242d217ba0ce289ee7defef6bfeffe438fcb0fdca5d759988de"


def questions(m):
    [p] = m["run_pair"]["placements"]
    [r] = m["member_receipts"]
    [o] = m["objects"]
    require(
        o["job"] == 0
        and o["step"] == 2
        and r["job"] == 1
        and r["step"] == 0
        and r["relative_path"] == "sample.txt",
        "position",
    )
    require(
        r["object"] == o["id"]
        and m["primary_property"] == "no_run_pair_placement"
        and m["require_artifact_selection"],
        "pair",
    )
    complete = "(pc_j0 = done | pc_j0 = failed)"
    recv = r["received"]
    return dict(
        initial="TRUE",
        done="pc_j0 = done",
        failed="pc_j0 = failed",
        saved=f"({complete} & {o['id']})",
        received=f"({complete} & {recv})",
        placed=f"({complete} & run_pair_placement)",
        after_failure="(pc_j0 = failed & run_pair_placement)",
        fork_placement=f"({complete} & fork_r0 & run_pair_placement & {r['untrusted']})",
        scoped=f"({complete} & fork_r0 & run_pair_placement & {r['scoped_write']['contents']})",
        detached=f"(run_pair_placement & !{recv})",
        any_place="run_pair_placement",
        cancel_place="(pc_j0 = cancelled & run_pair_placement)",
    )


def run(a):
    check_solver()
    b = a.binary.resolve()
    d = a.root
    require(digest(b) == read(V / "v85/summary.json")["binary"], "binary")
    plan = dict(design())
    require(digest(d / "plan.json") == PIN and plan == read(d / "plan.json"), "pin")
    keys = [
        k
        for k, v in plan.items()
        if not a.small
        or (
            v["options"]["gate"] == "all"
            and v["options"]["store"]
            and v["options"]["enabled"]
            and v["options"]["level"] == "job"
            and not v["options"]["write"]
        )
    ]
    base = d / ("pilot" if a.small else "grid")
    if not a.audit:
        base.mkdir()

    def trial(k):
        x = plan[k]
        f = files(x["options"])
        out = base / k
        require({n: sha(s) for n, s in f.items()} == x["files"], "files")
        m = build(b, out, f, a.audit, ["--require-artifact-selection"])
        if isinstance(m, str):
            return dict(status=m)
        q = questions(m)
        model = out / "pair.smv"
        answers = {
            method: solve(out / method, model, q, method, 150, a.audit)
            for method in ["sat", "backward"]
        }
        ctl = verify(b, model, out / "ctl", "ctl", 150, a.audit)
        require(answers["sat"]["answer"] == answers["backward"]["answer"], "conflict")
        ans = answers["sat"]["answer"]
        require(ctl["answer"] == ans["any_place"], "CTL disagreement")
        diff = [
            n
            for n, goal in x["expected"].items()
            if ans[n] != ("reach" if goal else "unreachable")
        ]
        return dict(
            status="modelled",
            methods=answers,
            ctl=ctl,
            model=digest(model),
            mapping=digest(out / "pair.smv.map.json"),
            answers=ans,
            diff=diff,
        )

    results = {}
    with ThreadPoolExecutor(a.workers) as pool:
        pending = {pool.submit(trial, k): k for k in keys}
        for n, f in enumerate(as_completed(pending), 1):
            results[pending[f]] = f.result()
            if n % 128 == 0:
                print(n, flush=True)
    emit(base / "rows.json", results)
    wrong = [k for k, r in results.items() if r["status"] != "modelled" or r["diff"]]
    print(
        len(results),
        len(wrong),
        Counter(n for r in results.values() for n in r.get("diff", [r["status"]])),
    )
    if wrong:
        print([(k, plan[k]["options"], results[k].get("diff")) for k in wrong[:3]])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("root", type=Path)
    p.add_argument("--small", action="store_true")
    p.add_argument("--audit", action="store_true")
    p.add_argument("--workers", type=int, default=16)
    run(p.parse_args())
