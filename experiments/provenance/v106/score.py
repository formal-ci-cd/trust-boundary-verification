"""Separate CLI timeouts with trailing error text from incomplete answers and contradictions."""

from pathlib import Path
from collections import Counter, defaultdict
from primary import read, emit, digest, require
from longstages import design99
import sys, json


def confirmed_timeout(folder):
    raw = read(folder / "record.json")
    data = (folder / "answer.json").read_text()
    result, end = json.JSONDecoder().raw_decode(data)
    require(
        digest(folder / "answer.json") == raw["log"]
        and digest(folder / "verify.log") == raw["check"],
        "signature",
    )
    require(
        result["status"] == "timeout"
        and raw["exit"]
        and not raw["timeout"]
        and data[end:].strip().endswith("timeout"),
        "timeout evidence",
    )
    log = (folder / "verify.log").read_text(errors="replace")
    return dict(
        totality_message="No deadlock state exists" in log,
        ctl_lines=log.count("-- specification "),
        seconds=result["seconds"],
    )


def main(s, d):
    expected = {k: x for k, (f, x) in design99()}
    cols = {
        "sat": d / "sat",
        "bdd": d / "retry/bdd",
        "ctl": s / "ctl",
        "coi": s / "coi",
    }
    records = {name: read(p / "rows.json") for name, p in cols.items()}
    pins = {name: digest(p / "rows.json") for name, p in cols.items()}
    require(
        digest(s / "models/rows.json")
        == "57b39d94f7faa55c904fe0662c6fa82b3d27adfad0b9907bd3c423e7af029a84"
        and all(v.keys() == expected.keys() for v in records.values()),
        "archive",
    )
    by_group = defaultdict(Counter)
    failures = {}
    stats = {}
    for k, p in expected.items():
        sat, bdd, ctl, coi = [records[id][k] for id in cols]
        reference = p["expected"]["scoped"]
        require(
            coi["match"]
            and coi["result"] == coi["expected"] == ctl["expected"]
            and coi["result"][2:] == [reference] * 2,
            "stages",
        )
        require(
            reference == bdd["answer"] and sat["answer"] in ("unknown", reference),
            "primary",
        )
        if not ctl["match"]:
            require(ctl["result"] == ["unknown"] * 4, "conflict")
            failures[k] = confirmed_timeout(s / "ctl" / k)
        for g in ["all", str(p["sizes"])]:
            z = by_group[g]
            z["n"] += 1
            z["sat_" + sat["answer"]] += 1
            z["bdd_" + bdd["answer"]] += 1
            z["full_completed"] += ctl["match"]
            z["full_timeout"] += not ctl["match"]
            z["coi_completed"] += coi["match"]
            z["saved"] += coi["result"][1] == "reach"
            z["placed"] += reference == "reach"
    for name, rows in records.items():
        stats[name] = round(
            max(
                (v["details"] if name in ("coi", "ctl") else v)["ms"]
                for v in rows.values()
            )
            / 1000,
            3,
        )
    emit(
        s / "summary.json",
        dict(coi=pins["coi"], ctl=pins["ctl"], timeouts=failures, groups=by_group),
    )
    emit(d / "summary.json", dict(pins=pins, groups=by_group, max_s=stats))
    print(by_group["all"], stats)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
