"""Separate the original discrepancy from a partition defined after inspecting witnesses."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path

from failure import PIN, assess, named, put, read, recipes, require, sha, spec
from transitions import frames

AUX = ["failed", "step_failure"]


def raw_example(src, prop, m):
    [member] = [t["received"] for t in m["member_receipts"] if t["job"] == 1]
    raw = (
        (src / "sat/result.log")
        .read_text()
        .split("BEGIN_" + prop + "_V16")[1]
        .split("END_" + prop + "_V16")[0]
    )
    state = {}
    for tag, _, row in frames(raw):
        if tag == "state":
            state.update(row)
    require(
        state[member] in ("TRUE", "FALSE")
        and state["cancelled_j1"] in ("TRUE", "FALSE"),
        "state",
    )
    return (int(state[member] == "TRUE"), int(state["cancelled_j1"] == "TRUE"))


def one(a, task):
    name, row, mode = task
    src = a.prior / name / mode
    k = name + "/" + mode
    prior = read(src / "record.json")
    m = read(src / "base.smv.map.json")
    require(
        sha(src / "model.smv") == prior["model"]
        and sha(src / "base.smv.map.json") == prior["mapping"],
        "model",
    )
    orig, _ = spec(m, row, mode)
    require(
        prior["sat"] == prior["backward"] and "unknown" not in prior["sat"].values(),
        "prior",
    )
    received = orig["receipt"]
    terms = {"initial": "TRUE"}
    for prop, r, c in product(AUX, [0, 1], [0, 1]):
        rv = received if r else "!" + received
        cv = "cancelled_j1" if c else "!cancelled_j1"
        terms[f"{prop}_{r}{c}"] = f"({orig[prop]} & {rv} & {cv})"
    observations = []
    for method in ("sat", "backward"):
        require(
            assess.verify_direct(src / method, src / "model.smv", orig, True)
            == prior[method],
            "archived answers",
        )
        d = a.output / k / method
        if not a.audit:
            d.mkdir(parents=True)
            put(
                d / "row.json",
                named.check(d, src / "model.smv", terms, method, 24, 150, True),
            )
        recipes.parse(
            (d / "commands").read_text(),
            terms.keys(),
            24 if method == "sat" else 0,
            True,
        )
        observations.append(assess.verify_direct(d, src / "model.smv", terms, True))
    require(
        observations[0] == observations[1]
        and "unknown" not in observations[0].values(),
        "disagreement",
    )
    data = observations[0]
    old = prior["sat"]
    diff = {}
    for prop in AUX:
        flags = [
            f"{i}{j}"
            for i, j in product([0, 1], repeat=2)
            if data[f"{prop}_{i}{j}"] == "reach"
        ]
        require(bool(flags) == (old[prop] == "reach"), "not exhaustive")
        if old[prop] != row["oracle"][mode][prop]:
            i, j = raw_example(src, prop, m)
            require(f"{i}{j}" in flags, "raw witness")
            diff[prop] = {"one": f"{i}{j}", "all": flags}
    print(k, flush=True)
    return {"name": k, "prior": old, "extra": data, "mismatch": diff}


def summarize(rows, plan):
    ag = Counter()
    counts = Counter()
    profiles = Counter()
    late = Counter()
    matrix = {}
    for row in rows:
        name, mode = row["name"].split("/")
        meta = plan[name]
        for prop, label in meta["oracle"][mode].items():
            ag["initial_queries"] += 1
            if label != row["prior"][prop]:
                require(prop in row["mismatch"], "new discrepancy")
                ag["initial_mismatch"] += 1
                profiles[
                    (meta["medium"], prop, ",".join(row["mismatch"][prop]["all"]))
                ] += 1
            if prop in AUX:
                ag["restricted_comparisons"] += 1
                if label != row["extra"][prop + "_10"]:
                    ag["restricted_mismatch"] += 1
        for prop, label in row["prior"].items():
            if label == "reach":
                counts[(mode, prop)] += 1
        if row["prior"]["l2"] == "reach" and row["prior"]["l2_done"] == "unreachable":
            late[(mode, meta["case"])] += 1
        if meta["right"] and meta["dirty"]:
            key = meta["flow"] + "/" + mode + "/" + meta["case"]
            value = [
                x
                for x in (
                    "l2",
                    "l2_success",
                    "l2_done",
                    "l2_failed",
                    "l2_in_failed_step",
                )
                if row["prior"][x] == "reach"
            ]
            require(matrix.setdefault(key, value) == value, "media drift")
    return {
        "n": len(rows),
        "totals": dict(ag),
        "counts": {"/".join(k): v for k, v in counts.items()},
        "lost_by_done": {"/".join(k): v for k, v in late.items()},
        "initial_discrepancies": {"/".join(k): v for k, v in profiles.items()},
        "write_untrusted": matrix,
    }


def main(a):
    require(sha(a.design / "design.json") == PIN, "plan")
    plan = read(a.design / "design.json")
    tasks = [(k, v, m) for k, v in plan.items() for m in ("free", "off")]
    if not a.audit:
        a.output.mkdir()
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = list(pool.map(lambda t: one(a, t), tasks))
    report = summarize(rows, plan)
    if not a.audit:
        put(a.output / "rows.json", rows)
        put(a.output / "report.json", report)
    require(
        rows == read(a.output / "rows.json")
        and report == read(a.output / "report.json"),
        "summary",
    )
    print(report["totals"], report["initial_discrepancies"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for arg in ("design", "prior", "output"):
        p.add_argument(arg, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
