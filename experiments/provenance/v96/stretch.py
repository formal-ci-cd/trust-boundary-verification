"""Fixed stress controls derived solely from the 12 wrong-receiver controls."""

from pathlib import Path
from itertools import product
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import sys, argparse, resource, time

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v95"), str(V / "v92")]
from parallel import (
    inputs,
    ref,
    design,
    require,
    emit,
    read,
    digest,
    build,
    solve,
    sha,
    check_solver,
)
from joint import SYMBOLS, safety


def create():
    plan = dict(design())
    rows = []
    for k, p in plan.items():
        for opt, values in p["options"].items():
            r = values["answers"]
            if r["loose"] and not r["scoped"]:
                rows.append([k, opt])
    require(
        len(rows) == 12 and rows == read(V / "v95/summary.json")["wrong_job"],
        "controls",
    )
    for n, (k, opt), flipped in product([0, 16, 64, 128], rows, [False, True]):
        x = plan[k]["x"].copy()
        bits = tuple(c == "1" for c in opt)
        if flipped:
            x["rights"] = x["rights"][::-1]
        e = ref(x, bits)
        require(
            e["external"] and e["scoped"] == flipped and e["left"] != e["right"],
            "design",
        )
        data = inputs(x, bits)
        name = "reader.yml"
        data[name] = data[name].replace(
            b"    steps:\n",
            b"    steps:\n" + n * b"      - run: echo tick > scratch.txt\n",
        )
        yield (
            f"{n:03d}-{k}-{opt}-{int(flipped)}",
            (
                data,
                dict(
                    n=n,
                    k=k,
                    opt=opt,
                    swapped=flipped,
                    files={p: sha(f) for p, f in data.items()},
                    expected={
                        q: ("reach" if e[q] else "unreachable")
                        for q in ("external", "scoped", "left", "right")
                    },
                ),
            ),
        )


def main(a):
    check_solver()
    resource.setrlimit(resource.RLIMIT_AS, (5 << 30, 5 << 30))
    b = a.binary.resolve()
    require(
        digest(b) == "7fab76c98c0ad96a4b7bd6cc794c2f7cbf25623373cd473cd46c3538ac6d5e5c",
        "binary",
    )
    d = a.root
    trials = dict(create())
    plan = {k: p for k, (data, p) in trials.items()}
    if a.stage == "freeze":
        d.mkdir()
        emit(d / "plan.json", plan)
        print(len(trials), digest(d / "plan.json"))
        return
    require(
        digest(d / "plan.json") == a.pin and read(d / "plan.json") == plan, "freeze"
    )
    out = d / a.stage
    if not a.audit:
        out.mkdir()
    prior = read(d / "models/rows.json") if a.stage != "models" else {}

    def trial(k):
        data, p = trials[k]
        sym = SYMBOLS["contents-write"]
        x = out / k
        m = d / "models" / k / "pair.smv"
        mapping = m.with_suffix(".smv.map.json")
        if a.stage == "models":
            meta = build(
                b,
                x,
                data,
                a.audit,
                ["--step-limit", "130", "--trace-pr-placement", "contents-write"],
            )
            require(
                isinstance(meta, dict) and meta["primary_property"] == "no_" + sym,
                "model",
            )
            jobs = meta["ir"]["jobs"]
            require(
                [len(j["steps"]) for j in jobs] == [2, 2, 2 + p["n"], 2 + p["n"]],
                "job lengths",
            )
            return dict(model=digest(m), mapping=digest(mapping))
        require(
            digest(m) == prior[k]["model"] and digest(mapping) == prior[k]["mapping"],
            "hash",
        )
        if a.stage == "coi":
            slots = sorted(
                read(mapping)["run_pair"]["placements"],
                key=lambda r: r["receipt"]["object"],
            )
            require([slot["receipt"]["job"] for slot in slots] == [2, 3], "receivers")
            terms = dict(
                initial="TRUE",
                scoped=sym,
                external=SYMBOLS["any"],
                left=slots[0]["pr_placed"],
                right=slots[1]["pr_placed"],
            )
            row = solve(x, m, terms, "backward", 900, a.audit)
            row["joint"] = row["answer"]
            row["answer"] = row["joint"]["scoped"]
            if row["joint"]["initial"] != "reach":
                row["answer"] = "unknown"
        else:
            limit = 240 if a.stage == "sat" else 1200
            row = safety(b, m, x, a.stage, sym, limit, a.audit, 12)
        row["expected"] = p["expected"]["scoped"]
        emit(x / "summary.json", row)
        return row

    rows = {}
    with ThreadPoolExecutor(a.workers) as pool:
        jobs = {pool.submit(trial, k): k for k in sorted(trials, reverse=True)}
        for i, f in enumerate(as_completed(jobs), 1):
            rows[jobs[f]] = f.result()
            if i % 4 == 0:
                print(
                    time.strftime("%X"),
                    i,
                    Counter(q.get("answer") for q in rows.values()),
                    flush=True,
                )
    emit(out / "rows.json", rows)
    print(Counter((r.get("expected"), r.get("answer")) for r in rows.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("root", type=Path)
    p.add_argument("stage", choices=["freeze", "models", "coi", "sat", "bdd"])
    p.add_argument("--audit", action="store_true")
    p.add_argument("--pin")
    p.add_argument("--workers", type=int, default=12)
    main(p.parse_args())
