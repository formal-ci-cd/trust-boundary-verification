"""Asymmetric receiver lengths. Classifier uses only the archive key and model, without reference labels."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
from itertools import product
import sys, resource, argparse, time

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v97"))
from joint97 import H, trial, read, emit, digest, require, check_solver
from stretch import inputs, build, safety, solve, sha
from parallel import BITS


def design99():
    for i, (store, take, idx, sizes) in enumerate(
        product(BITS, BITS, [0, 1], [(37, 8), (8, 85), (169, 12)])
    ):
        x = dict(
            origin="fork",
            medium="artifact",
            take=take,
            rights=[idx == 0, idx == 1],
            equal=True,
            enabled=True,
        )
        data = inputs(x, store)
        chunks = data["reader.yml"].split(b"    steps:\n")
        require(len(chunks) == 3, "two receivers")
        data["reader.yml"] = chunks[0] + b"".join(
            b"    steps:\n" + b"      - run: echo tick > scratch.txt\n" * n + chunk
            for n, chunk in zip(sizes, chunks[1:], strict=True)
        )
        receives = [a and b for a, b in zip(store, take, strict=True)]
        expect = dict(
            initial=True,
            external=any(receives),
            scoped=receives[idx],
            left=receives[0],
            right=receives[1],
        )
        yield (
            f"c{i:03d}",
            (
                data,
                dict(
                    files={n: sha(v) for n, v in data.items()},
                    sizes=list(sizes),
                    index=idx,
                    store=list(store),
                    take=list(take),
                    expected={
                        n: "reach" if v else "unreachable" for n, v in expect.items()
                    },
                ),
            ),
        )


def classify(b, s, d, models, k, mode, audit):
    path = s / "models" / k / "pair.smv"
    meta = path.with_suffix(".smv.map.json")
    require(models[k] == dict(model=digest(path), mapping=digest(meta)), "hash")
    if mode == "bdd":
        return safety(b, path, d, "bdd", H, 1500, audit)
    if mode == "coi":
        slots = sorted(
            read(meta)["run_pair"]["placements"], key=lambda p: p["receipt"]["object"]
        )
        terms = dict(
            initial="TRUE",
            external="pr_placement",
            scoped=H,
            left=slots[0]["pr_placed"],
            right=slots[1]["pr_placed"],
        )
        return solve(d, path, terms, "backward", 900, audit)
    if not audit:
        d.mkdir()
    direct = safety(b, path, d / "sat", "sat", H, 240, audit, 12)
    decision = dict(answer=direct["answer"], method="direct", direct=direct)
    if decision["answer"] == "unknown" and direct["reason"] in (
        "inconclusive",
        "timeout",
    ):
        extra = trial(s, d / "aux", models, k, audit)
        decision.update(aux=extra, method="undecided")
        if extra["proof"]["proved"]:
            decision.update(answer="unreachable", method="lemma")
        elif extra["hit"]:
            decision.update(answer="reach", method="replay")
    return decision


def run(a):
    check_solver()
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    b = a.binary.resolve()
    require(
        digest(b) == "7fab76c98c0ad96a4b7bd6cc794c2f7cbf25623373cd473cd46c3538ac6d5e5c",
        "binary",
    )
    d = a.root
    inputs0 = dict(design99())
    plan = {k: r for k, (f, r) in inputs0.items()}
    if a.stage == "freeze":
        d.mkdir()
        emit(d / "plan.json", plan)
        print(len(plan), digest(d / "plan.json"))
        return
    require(
        read(d / "plan.json") == plan and digest(d / "plan.json") == a.pin, "frozen"
    )
    base = d / a.stage
    if not a.audit:
        base.mkdir()
    records = read(d / "models/rows.json") if a.stage != "models" else {}

    def one(k):
        out = base / k
        if a.stage == "models":
            meta = build(
                b,
                out,
                inputs0[k][0],
                a.audit,
                ["--step-limit", "171", "--trace-pr-placement", "contents-write"],
            )
            require(
                isinstance(meta, dict)
                and meta["primary_property"] == "no_" + H
                and meta["properties"]["no_" + H] == "AG !" + H,
                "model",
            )
            require(
                [len(j["steps"]) for j in meta["ir"]["jobs"]]
                == [2, 2, *[n + 2 for n in plan[k]["sizes"]]],
                "bounds",
            )
            return dict(
                model=digest(out / "pair.smv"),
                mapping=digest(out / "pair.smv.map.json"),
            )
        answer = classify(b, d, out, records, k, a.stage, a.audit)
        emit(out / "check.json", answer)
        return answer

    keys = sorted(plan, key=lambda k: -sum(plan[k]["sizes"]))
    got = {}
    with ThreadPoolExecutor(a.workers) as pool:
        jobs = {pool.submit(one, k): k for k in keys}
        for i, f in enumerate(as_completed(jobs), 1):
            got[jobs[f]] = f.result()
            if i % 4 == 0:
                print(time.strftime("%X"), i, flush=True)
    emit(base / "rows.json", got)
    print(Counter(str(x.get("method", x.get("reason"))) for x in got.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("root", type=Path)
    p.add_argument("stage", choices=["freeze", "models", "combined", "bdd", "coi"])
    p.add_argument("--pin")
    p.add_argument("--audit", action="store_true")
    p.add_argument("--workers", type=int, default=12)
    run(p.parse_args())
