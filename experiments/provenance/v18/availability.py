"""Neutral receipt and access observations on archived offline models only."""

import argparse
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v16"))
from checker16 import solve
from cohort import digest, read, require, write


def questions(m, mode):
    names = [x["received"] for x in m["object_receipts"]]
    require(names and m["opaque_reads"]["disabled"] == (mode == "off"), "model group")
    terms = {"receipt": "(" + " | ".join(names) + ")"}
    obs = m["received_reads"]
    if obs["explicit"]:
        terms["explicit"] = "received_explicit_shared_read"
    if obs["opaque"]:
        terms["decline"] = "received_opaque_shared_not_read"
        if mode == "free":
            terms["choice"] = "received_opaque_shared_read"
    return terms


def tasks(root):
    rows = read(root / "records.json")
    require(len(rows) == 1000 and len({r["key"] for r in rows}) == 1000, "sample")
    eligible = [r for r in rows if r.get("media")]
    require(len(eligible) == 92, "paired denominator")
    return [
        (mode, r if mode == "free" else r["off"])
        for r in eligible
        for mode in ("free", "off")
    ]


def merge(root, batches):
    cells = {}
    for mode, r in tasks(root):
        k = r["key"]
        ident = mode + "/" + k
        d = root / ident
        require(digest(d / "model.smv.map.json") == r["mapping"], k)
        cells[ident] = {
            x: "unknown" for x in questions(read(d / "model.smv.map.json"), mode)
        }
        for old in batches:
            q = old / ident
            f = q / "final.json"
            if not f.exists():
                continue
            row = read(f)
            require(
                row["key"] == ident
                and row["base"] == r["model"]
                and digest(q / "q.smv") == row["model"]
                and digest(q / "result.log") == row["log"],
                ident,
            )
            for name, value in row["answers"].items():
                if name == "initial" or value == "unknown":
                    continue
                require(
                    row["answers"]["initial"] == "reach"
                    and value in ("reach", "unreachable")
                    and cells[ident][name] in ("unknown", value),
                    ident + " " + name,
                )
                cells[ident][name] = value
    return cells


def main(args):
    work = tasks(args.root)
    prior = merge(args.root, args.prior)
    args.output.mkdir()
    for mode in ("free", "off"):
        (args.output / mode).mkdir()
    queue = []
    for mode, r in work:
        key = mode + "/" + r["key"]
        if args.only and key not in args.only:
            continue
        if "unknown" in prior[key].values():
            queue.append((mode, r))
    if args.only:
        require(len(queue) == len(set(args.only)), "selection")
    if args.heavy_first:
        queue.sort(key=lambda z: -z[1]["bytes"])
    write(
        args.output / "settings.json",
        {
            "solver": digest(Path(shutil.which("NuSMV"))),
            "timeout": args.timeout,
            "bound": args.bound,
            "method": args.method,
            "workers": args.workers,
            "prior": [str(x) for x in args.prior],
            "queue": [mode + "/" + r["key"] for mode, r in queue],
        },
    )

    def one(task):
        mode, r = task
        key = mode + "/" + r["key"]
        src = args.root / key
        d = args.output / key
        d.mkdir()
        require(digest(src / "model.smv") == r["model"], key)
        questions_here = questions(read(src / "model.smv.map.json"), mode)
        terms = {
            "initial": "TRUE",
            **{k: v for k, v in questions_here.items() if prior[key][k] == "unknown"},
        }
        result = solve(args, key, src, d, terms)
        result["base"] = r["model"]
        write(d / "final.json", result)
        print(
            key,
            result["ms"],
            result["status"],
            Counter(result["answers"].values()),
            flush=True,
        )

    with ThreadPoolExecutor(args.workers) as pool:
        list(pool.map(one, queue))
    report = merge(args.root, args.prior + [args.output])
    write(args.output / "cells.json", report)
    counts = {
        mode: {
            q: Counter(
                v[q] for k, v in report.items() if k.startswith(mode + "/") and q in v
            )
            for q in ("receipt", "explicit", "decline", "choice")
        }
        for mode in ("free", "off")
    }
    write(args.output / "counts.json", counts)
    print(counts)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--prior", nargs="+", default=[], type=Path)
    p.add_argument("--workers", type=int, default=3)
    p.add_argument("--method", choices=["sat", "backward", "bdd"], default="sat")
    p.add_argument("--timeout", type=int, default=30)
    p.add_argument("--bound", type=int, default=32)
    p.add_argument("--only", nargs="+")
    p.add_argument("--heavy-first", action="store_true")
    main(p.parse_args())
