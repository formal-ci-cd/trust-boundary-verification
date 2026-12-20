"""Verify the fixed two-writer family and audit each result with the same manifest."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
import argparse, sys
from cases81 import design, render, sha, V
from experiment import build, check_solver, read, emit, solve, digest, require

PIN = "9f941d59336819ab1e6120bfa9776ddebbe77d11c00b865c213569791fb2a253"


def queries(m, x):
    pair = m["run_pair"]
    require(
        (pair["from"], pair["to"]) == (0, 1) and not pair["without_named_member"],
        "pair",
    )
    require(
        m["primary_property"] == "no_run_pair_placement"
        and m["properties"][m["primary_property"]] == "AG !run_pair_placement",
        "property",
    )
    sources = {o["id"]: o for o in m["objects"]}
    require(len(sources) == 2 and len(pair["placements"]) == 2, "two slots")
    placements = {}
    receipts = {r["received"]: r for r in m["member_receipts"]}
    for p in pair["placements"]:
        r = receipts[p["member_receipt"]]
        require(all(r[k] == v for k, v in p["receipt"].items()), "binding")
        o = sources[r["object"]]
        j = o["job"]
        require(j in (0, 1) and o["step"] == 1 and o["name"] == "box" + str(j), "owner")
        require(
            r["job"] == 2
            and r["step"] == (3 if x["reverse"] == (j == 0) else 1)
            and r["relative_path"] == "sample.txt",
            "placement",
        )
        placements[j] = (p, r)
    (p0, r0), (p1, r1) = placements[0], placements[1]
    require(p0["file"] == p1["file"] and r0["destination"] == r1["destination"], "path")
    f = p0["file"]
    a = p0["placed"]
    b = p1["placed"]
    return dict(
        initial="TRUE",
        saved0=r0["object"],
        saved1=r1["object"],
        first=a,
        second=b,
        both=f"({a} & {b})",
        place="run_pair_placement",
        broken=f"((run_pair_placement xor ({a} | {b})) | ({a} & !{r0['received']}) | ({b} & !{r1['received']}))",
        kept=f"(pc_j2 = done & {f} & {f}_shared)",
        ended="(pc_j2 = done & run_pair_placement)",
        from_fork=f"(fork_r0 & (({a} & {r0['untrusted']}) | ({b} & {r1['untrusted']})))",
    )


def main(a):
    check_solver()
    b = a.binary.resolve()
    require(digest(b) == read(V / "v79/summary.json")["compiler"], "binary")
    plan = a.d / "plan.json"
    data = read(plan)
    require(digest(plan) == PIN and data == dict(design()), "plan")
    out = a.d / ("pilot" if a.small else "grid")
    if not a.audit:
        out.mkdir()
    keys = [
        k
        for i, k in enumerate(data)
        if not a.small
        or i % 1536
        in (
            0,
            1,
            4,
            8,
            16,
            32,
            47,
            48,
            52,
            64,
            96,
            192,
            288,
            384,
            432,
            512,
            768,
            960,
            1152,
            1535,
        )
    ]

    def run(k):
        x = data[k]["options"]
        d = out / k
        f = render(x)
        require({n: sha(v) for n, v in f.items()} == data[k]["files"], "material")
        m = build(b, d, f, a.audit)
        if isinstance(m, str):
            return dict(status=m)
        q = queries(m, x)
        goal = data[k]["expected"]
        require(q.keys() == goal.keys(), "query")
        results = {
            w: solve(d / w, d / "pair.smv", q, w, 90, a.audit)
            for w in ["sat", "backward"]
        }
        replies = {}
        for name in q:
            known = {r["answer"][name] for r in results.values()} - {"unknown"}
            require(len(known) <= 1, "methods")
            replies[name] = next(iter(known), "unknown")
        errors = [
            name
            for name, v in replies.items()
            if v != "unknown" and (v == "reach") != goal[name]
        ]
        return dict(
            status="tested",
            answers=replies,
            errors=errors,
            methods=results,
            model=digest(d / "pair.smv"),
            mapping=digest(d / "pair.smv.map.json"),
        )

    rows = {}
    with ThreadPoolExecutor(a.workers) as pool:
        for n, (k, v) in enumerate(zip(keys, pool.map(run, keys), strict=True), 1):
            rows[k] = v
            if n % 256 == 0:
                print(n, flush=True)
    emit(out / "records.json", rows)
    bad = {
        k: v.get("errors", [])
        for k, v in rows.items()
        if v.get("errors") or v["status"] != "tested"
    }
    print(
        len(rows),
        Counter(v["status"] for v in rows.values()),
        len(bad),
        Counter(t for v in bad.values() for t in v),
        flush=True,
    )
    print([(k, v, data[k]["options"]) for k, v in list(bad.items())[:2]])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("binary", type=Path)
    p.add_argument("d", type=Path)
    p.add_argument("--small", action="store_true")
    p.add_argument("--audit", action="store_true")
    p.add_argument("--workers", type=int, default=12)
    main(p.parse_args())
