"""Separate type, destination tracking and named receipt in six post-hoc comparisons."""

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v18"))
from assess import verify_direct
from windows import compile_one, design, digest, named, read, require, write


def select(a):
    tasks = design(a.root)
    selected = {
        key: c
        for key, c in read(a.root / "named/plan.json").items()
        if c["folder"].startswith("typed-expand/")
        and "free/" + c["folder"].split("/")[1] in tasks
    }
    require(
        len(selected) == 21 and len({v["folder"] for v in selected.values()}) == 6,
        "cases",
    )
    return selected


def model(a, k, case, version):
    source = case["folder"].split("/")[1]
    path = a.root / "cohort/free" / source / "input.yml"
    types = a.types / source / "types.json"
    require(digest(path) == case["source"] and digest(types) == case["types"], "source")
    label = source if version == "tracking" else k
    d = a.out / version / label
    if not d.exists():
        require(not a.audit, "missing")
        if version == "tracking":
            opts = ["--track-received-paths"]
        else:
            opts = [
                "--trace-received-reads"
                if version == "typed"
                else "--track-received-paths",
                "--trace-lineage",
                case["obj"] + ":" + (case["member"] or "."),
                "--scenario",
                types.resolve(),
            ]
        observed = compile_one(a.binary.resolve(), d.parent, path, label, opts)
        write(d / "compile.json", observed)
    obs = read(d / "compile.json")
    require(
        obs.get("flat")
        and obs["input"] == digest(d / "input.yml") == case["source"]
        and obs["model"] == digest(d / "model.smv")
        and obs["mapping"] == digest(d / "model.smv.map.json"),
        str(d),
    )
    if version == "tracking":
        require(
            obs["model"] == digest(path.parent / "model.smv")
            and obs["named"] == obs["added"] == 0,
            "tracking alone",
        )
        return
    if version == "both":
        require(
            obs["model"] == digest(a.root / "named" / k / "model.smv")
            and obs["mapping"] == digest(a.root / "named" / k / "model.smv.map.json"),
            "combined model drift",
        )
    else:
        require(obs["added"] == 0 and obs["missing"] > 0, "expected gap")
    return d, read(d / "model.smv.map.json")


def main(a):
    plan = select(a)
    expanded = read(a.root / "overall/members.json")
    if not a.audit:
        a.out.mkdir()
        for name in ("tracking", "typed", "both"):
            (a.out / name).mkdir()
        write(a.out / "plan.json", plan)
    require(plan == read(a.out / "plan.json"), "plan drift")
    records = {}
    totals = Counter()
    for k, c in plan.items():
        model(a, k, c, "tracking")
        _, after = model(a, k, c, "both")
        d, before = model(a, k, c, "typed")
        require(
            before["member_receipts"] == after["member_receipts"], "candidate drift"
        )
        q = named.questions(c, before)
        require(q == named.questions(c, after), "different queries")
        pair = {v: expanded[k][v]["answer"] for v in ["receipt", "choice", "decline"]}
        result = {}
        for method in ["sat", "backward"]:
            dest = d / method
            if not a.audit:
                dest.mkdir()
                row = named.check(dest, d / "model.smv", q, method, 8, a.timeout)
                write(dest / "row.json", row)
            answer = verify_direct(dest, d / "model.smv", q, True)
            for item, x in answer.items():
                if x != "unknown":
                    require(x == result.setdefault(item, x), "verdict conflict")
            if len(result) == len(q):
                break
        records[k] = {
            "type_only": {x: result.get(x, "unknown") for x in pair},
            "both": pair,
        }
        for x, y in pair.items():
            totals[x + "_" + result.get(x, "unknown") + "_" + y] += 1
        print(k, records[k]["type_only"], flush=True)
    out = {"inputs": 6, "members": len(plan), "changes": dict(totals)}
    if not a.audit:
        write(a.out / "records.json", records)
        write(a.out / "summary.json", out)
    require(
        records == read(a.out / "records.json") and out == read(a.out / "summary.json"),
        "report",
    )
    print(out)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for arg in ("binary", "root", "types", "out"):
        p.add_argument(arg, type=Path)
    p.add_argument("--audit", action="store_true")
    p.add_argument("--timeout", type=int, default=120)
    main(p.parse_args())
