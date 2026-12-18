"""Partition each existing synthetic query without changing initial states or transitions."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

from measure import (
    PIN,
    assess,
    digest,
    named,
    paths,
    queries,
    read,
    recipes,
    require,
    write,
)

PROBES = ["initial", "receipt_success", "untrusted", "l1", "origin", "l2"]


def trial(a, k, c):
    paths(a, c)
    src = a.first / k
    raw = a.original[k]
    model = src / "model.smv"
    require(
        digest(model) == raw["model"]
        and digest(src / "model.smv.map.json") == raw["mapping"],
        "identity",
    )
    q = queries(read(src / "model.smv.map.json"))
    terms = {"initial": "TRUE"}
    for fork, sent in product([0, 1], repeat=2):
        both = (
            ("" if fork else "!")
            + "fork_r0 & "
            + ("" if sent else "!")
            + "send_write_tokens"
        )
        for name in PROBES:
            terms[f"{name}_{fork}{sent}"] = f"({both} & {q[name]})"
    methods = []
    for method in ["sat", "backward"]:
        require(
            assess.verify_direct(src / method, model, q, True) == raw[method], "old"
        )
        d = a.out / k / method
        if not a.audit:
            d.mkdir(parents=True)
            write(d / "row.json", named.check(d, model, terms, method, 24, 240, True))
        recipes.parse(
            (d / "commands").read_text(),
            terms.keys(),
            24 if method == "sat" else 0,
            True,
        )
        methods.append(assess.verify_direct(d, model, terms, True))
    require(
        methods[0] == methods[1] and "unknown" not in methods[0].values(), "unknown"
    )
    row = methods[0]
    for name in PROBES:
        hits = any(
            row[f"{name}_{i}{j}"] == "reach" for i, j in product([0, 1], repeat=2)
        )
        require(
            hits == (raw["sat"][name] == "reach") == (raw["backward"][name] == "reach"),
            "union",
        )
    print(k, flush=True)
    return row


def main(a):
    require(digest(a.root / "plan.json") == PIN, "pin")
    a.original = read(a.first / "rows.json")
    plan = {
        k: c
        for k, c in read(a.root / "plan.json").items()
        if c["trigger"] == "pull_request"
    }
    require(len(plan) == 48, "subset")
    if not a.audit:
        a.out.mkdir()
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = dict(
            zip(plan, pool.map(lambda k: trial(a, k, plan[k]), plan), strict=True)
        )
    result = {}
    for med in ("artifact", "cache", "cross"):
        den = Counter()
        for k, r in rows.items():
            if plan[k]["medium"] != med:
                continue
            den.update(name for name, value in r.items() if value == "reach")
        result[med] = {k: den[k] for k in next(iter(rows.values()))}
    if not a.audit:
        write(a.out / "rows.json", rows)
        write(a.out / "totals.json", result)
    require(
        rows == read(a.out / "rows.json") and result == read(a.out / "totals.json"),
        "drift",
    )
    print(
        {
            k: {p: n for p, n in v.items() if p.startswith("l2_")}
            for k, v in result.items()
        }
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for arg in ("root", "first", "out"):
        p.add_argument(arg, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
