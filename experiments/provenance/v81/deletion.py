"""Post-observation diagnosis. Never overwrite the first reference or its score."""

from batch81 import (
    check_solver,
    read,
    digest,
    require,
    emit,
    solve,
    build,
    queries,
    V,
    PIN,
)
from cases81 import canonical, design, render, sha
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import sys, argparse
from pathlib import Path


def expected(x, force):
    # Independently simulate each concrete receipt opportunity in order.
    store = [x["store0"], x["store1"]]
    executed = [False, False]
    available = x["pre"]
    shared = False
    running = x["enabled"]
    for i, j in enumerate([1, 0] if x["reverse"] else [0, 1]):
        if not running:
            break
        if (
            store[j]
            and x["get" + str(j)]
            and (x["medium"] == "artifact" or x["origin"] == "main")
        ):
            available = True
            shared = True
            executed[j] = True
        if i == 0 and x["mid"] == "delete":
            if not available and not force:
                running = False
            available = False
            shared = False
        if x["mid"] == "same" and i == 0 or x["end"] and i == 1:
            available = True
            shared = False
    return dict(
        initial=True,
        saved0=store[0],
        saved1=store[1],
        first=executed[0],
        second=executed[1],
        both=all(executed),
        place=any(executed),
        broken=False,
        kept=running and shared,
        ended=running and any(executed),
        from_fork=any(executed) and x["origin"] == "fork",
    )


def changed(x):
    f = render(x)
    v = f["reader.yml"]
    require(v.count(b"run: rm ") == 1, "exactly one removal")
    f["reader.yml"] = v.replace(b"run: rm ", b"run: rm -f ")
    return f


def prepare(d):
    require(digest(d / "plan.json") == PIN, "first plan")
    inputs = read(d / "plan.json")
    require(inputs == dict(design()), "frozen")
    proof = {}
    for k, r in inputs.items():
        x = r["options"]
        normal = expected(x, False)
        forced = expected(x, True)
        require(
            forced == r["expected"], "first reference differs from forced reference"
        )
        if normal == forced:
            continue
        proof[k] = dict(
            normal=normal,
            forced=forced,
            modified={n: sha(v) for n, v in changed(x).items()},
        )
    return proof


def atom(v):
    return "v" + v.encode().hex()


def main(a):
    check_solver()
    b = a.binary.resolve()
    d = a.root
    require(digest(b) == read(V / "v79/summary.json")["compiler"], "compiler")
    p = prepare(d)
    if a.freeze:
        emit(d / "diagnostic.json", p)
        print(len(p), digest(d / "diagnostic.json"))
        return
    require(
        digest(d / "diagnostic.json") == a.pin and read(d / "diagnostic.json") == p,
        "supplement",
    )
    plan = read(d / "plan.json")
    dest = d / ("delete-pilot" if a.small else "delete-trials")
    if not a.audit:
        dest.mkdir()
    keys = list(p)
    if a.small:
        keys = [k for i, k in enumerate(keys) if i % 8 == 0]

    def run(k):
        original = d / "grid" / k
        x = plan[k]["options"]
        rows = {}
        for mode in ["normal", "forced"]:
            out = dest / k / mode
            if mode == "normal":
                source = original
                for name, h in plan[k]["files"].items():
                    require(digest(original / name) == h, "source")
                m = read(original / "pair.smv.map.json")
            else:
                source = out / "model"
                m = build(b, source, changed(x), a.audit)
            model = source / "pair.smv"
            orig = queries(m, x)
            [path] = {s["file"] for s in m["run_pair"]["placements"]}
            terms = dict(
                initial="TRUE",
                missing=f"(pc_j2 = s2 & !{path})",
                failed_and_skipped=f"(pc_j2 = failed & outcome_j2_s2 = {atom('failure')} & outcome_j2_s3 = {atom('skipped')})",
                successful=f"(pc_j2 = done & outcome_j2_s2 = {atom('success')} & outcome_j2_s3 = {atom('success')} & run_pair_placement)",
                placed=orig["place"],
            )
            expect = {
                "initial": True,
                "missing": True,
                "failed_and_skipped": mode == "normal",
                "successful": mode == "forced",
                "placed": mode == "forced",
            }
            methods = {
                w: solve(out / w, model, terms, w, 120, a.audit)
                for w in ["sat", "backward"]
            }
            rows[mode] = dict(expected=expect, model=digest(model), methods=methods)
        return rows

    with ThreadPoolExecutor(10) as pool:
        stats = dict(zip(keys, pool.map(run, keys), strict=True))
    emit(dest / "results.json", stats)
    c = Counter()
    for r in stats.values():
        for mode, t in r.items():
            for method, m in t["methods"].items():
                for q, w in t["expected"].items():
                    v = m["answer"][q]
                    c[
                        mode
                        + "/"
                        + method
                        + "/"
                        + (
                            "unknown"
                            if v == "unknown"
                            else "match"
                            if (v == "reach") == w
                            else "different/" + q
                        )
                    ] += 1
    print(len(stats), c)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("root", type=Path)
    for n in ("freeze", "small", "audit"):
        p.add_argument("--" + n, action="store_true")
    p.add_argument("--pin")
    main(p.parse_args())
