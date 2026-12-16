"""Check every original observation separately. Missing names never substitute a negative."""

import json
import sys
from collections import Counter
from pathlib import Path

from layout_check import PIN as LAYOUT
from verify import PIN, check, read, sha

# isort: split
from records import lines
from synth_audit import check_log


def obligations(root, entry, queries):
    answer = None
    for engine in ["bdd", "sat"]:
        rec = entry[engine]
        keys = list(queries)
        log = root / (engine + ".log")
        req = root / (engine + ".in")
        check(sha(log) == rec["log"] and sha(req) == rec["commands"], "paired evidence")
        if rec["exit"] or rec["timeout"] or "answers" not in rec:
            return "unknown"
        obs = check_log(root, engine, rec)
        check(set(keys) == set(obs), "different predicates")
        if answer is not None and obs != answer:
            return "disagree"
        answer = obs
    return "match" if queries == answer else "mismatch"


def original(root, d):
    pins = read(d / "pins.json")
    db = d / "results.jsonl"
    check(
        sha(db) == pins["rows"] and pins["design"] == sha(root / "simple/design.json") == PIN,
        "sample drift",
    )
    cases = read(root / "simple/design.json")
    rows = lines(db)
    check(len(cases) == len(rows) == 140 and [x["key"] for x in rows] == list(cases), "sample")
    totals = Counter()
    miss = Counter()
    actual = {}
    for row in rows:
        k = row["key"]
        wd = d / k
        check(
            sha(wd / "demo.yml") == row["input"]
            and (wd / "demo.yml").read_text() == cases[k]["yaml"],
            "input",
        )
        check(sha(wd / "base.smv") == row["base"], "base")
        coarse = check_log(wd, "bdd", row["coarse"])
        check(coarse["source_step"], "unreachable source")
        if "fine" in row:
            status = obligations(wd / "fine", row["fine"], cases[k]["expect"])
            check(sha(wd / "tagged.smv") == row["tagged"], "model")
        else:
            check(row["missing"] or "no_receipt" in row, "not accounted")
            status = "unexpressed"
        check(row["status"] == status, k)
        totals[status] += 1
        if status != "match":
            miss[k.split("-")[-1]] += 1
        actual[k] = {
            "status": status,
            "coarse": coarse,
            "model": row["base"],
            "tag": row.get("tagged"),
        }
    return {"counts": totals, "incomplete": miss}, actual


def layout(root, d):
    dataset = root / "layouts/design.json"
    pins = read(d / "pins.json")
    check(
        pins["input"] == sha(dataset) == LAYOUT and pins["rows"] == sha(d / "rows.jsonl"),
        "layout pins",
    )
    cases = read(dataset)
    rows = lines(d / "rows.jsonl")
    check(
        len(rows) == len(cases) == 80 and [x["key"] for x in rows] == list(cases), "layout length"
    )
    scores = Counter()
    traced = Counter()
    positive = Counter()
    for r in rows:
        k = r["key"]
        meta = cases[k]
        wd = d / k
        check(
            sha(wd / "input.yml") == r["input"]
            and (wd / "input.yml").read_text() == meta["yaml"]
            and sha(wd / "base.smv") == r["smv"],
            "inputs",
        )
        exp = meta["expect"]
        p = obligations(wd, r["base"], {"source": True, "placed": exp["placed"]})
        tag = (
            obligations(wd / "fine", r["fine"], {x: exp[x] for x in ["linked", "overwritten"]})
            if "fine" in r
            else "unexpressed"
        )
        check((p, tag) == (r["placement"], r["origin"]), "verdict")
        scores[p] += 1
        traced[tag] += 1
        if exp["placed"]:
            positive[tag] += 1
    return {"placement": scores, "origin": traced, "origin_among_expected_placements": positive}


def audit(root, latest):
    report = {}
    records = {}
    for phase in ["before", "after"] + (["final"] if latest else []):
        report[phase], records[phase] = original(root, root / phase)
    for name in ["layout0", "layout1"]:
        report[name] = layout(root, root / name)
    for phase, d in [("after", "none")] + ([("final", "none-final")] if latest else []):
        result = read(root / d / "report.json")
        check(
            set(result) == {k for k in records[phase] if k.endswith("-different")}
            and len(result) == 14,
            "changed subset",
        )
        for k, r in result.items():
            wd = root / d / k
            check(
                r["original"] == records[phase][k]["model"] and sha(wd / "test.smv") == r["model"],
                "other model",
            )
            check(
                check_log(wd, "bdd", r["bdd"]) == {"attempted": True, "any_transfer": False},
                "other answers",
            )
        report[phase]["separate_non_transfer"] = len(result)
    for target in list(records)[1:]:
        report["before-" + target] = {
            "transitions": Counter(
                r["status"] + " -> " + records[target][k]["status"]
                for k, r in records["before"].items()
            ),
            "changed_available": Counter(
                str(r["coarse"]["available"])
                + " -> "
                + str(records[target][k]["coarse"]["available"])
                for k, r in records["before"].items()
            ),
        }
    if latest:
        report["after_to_final"] = sum(
            r != records["final"][k] for k, r in records["after"].items()
        )
    print(report)
    (root / ("audit.json" if latest else "interim.json")).write_text(
        json.dumps(report, sort_keys=True, indent=2) + "\n"
    )


if __name__ == "__main__":
    audit(Path(sys.argv[1]), len(sys.argv) == 2)
