"""Unrestricted receipt queries for inconclusive constrained paths."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from checker16 import solve
from paired import get
from scan import digest, require, write


def one(args, task):
    key, mode = task
    source = args.bench / mode / key
    dest = args.output / (mode + "-" + key)
    dest.mkdir()
    m = get(source / "model.smv.map.json")
    receives = m[args.kind + "_receipts"]
    seen = sorted({r["received"] for r in receives})
    require(seen, "missing observer")
    terms = {"initial": "TRUE", "received": "(" + " | ".join(seen) + ")"}
    if args.method == "sat":
        # Additional goals forbid both receipt and an impossible ordering.
        by_id = {o["id"]: o for o in m["objects"]}
        guards = []
        absent = set()
        for k in sorted({r["object"] for r in receives}):
            o = by_id[k]
            j, s = o["job"], o["step"]
            previous = ["waiting"] + [f"s{i}" for i in range(s + 1)]
            bad = f"pc_j{j} in {{" + ", ".join(previous) + "}"
            valid = f"outcome_j{j}_s{s} = v73756363657373"
            armed = k + "_armed"
            absent.add(k)
            if armed in m["variables"]:
                absent.add(armed)
                k = f"({k} | {armed})"
            guards.append(f"({k} & (!({valid}) | {bad}))")
        terms["order_or_received"] = "(" + " | ".join(guards + seen) + ")"
        terms["saved_or_received"] = "(" + " | ".join(sorted(absent) + seen) + ")"
    result = solve(args, key, source, dest, terms)
    a = result["answers"]
    verdict = a["received"]
    if "unreachable" in a.values():
        require(verdict != "reach", "proof conflicts with trace")
        verdict = "unreachable"
    print(mode, key, a, flush=True)
    return {
        "mode": mode,
        "key": key,
        "model": digest(source / "model.smv"),
        "verdict": verdict,
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("bench", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("kind", choices=["object", "member"])
    p.add_argument("cases", nargs="+")
    p.add_argument("--timeout", type=int, default=60)
    p.add_argument("--bound", type=int, default=12)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--method", choices=["backward", "sat"], default="sat")
    args = p.parse_args()
    tasks = [(k, m) for k in args.cases for m in ["watch", "strict"]]
    args.output.mkdir()
    with ThreadPoolExecutor(args.workers) as pool:
        rows = list(pool.map(lambda task: one(args, task), tasks))
    write(args.output / "all.json", rows)
    print(Counter((r["mode"], r["verdict"]) for r in rows))


if __name__ == "__main__":
    main()
