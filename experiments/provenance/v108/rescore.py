"""Re-read raw windows, preserving the strict first-pass results (NuSMV may prefix a prompt)."""

import re, sys
from pathlib import Path
from collections import Counter, defaultdict
from factor import digest, read, require, emit


def decode(text, mode):
    prefix = (
        "-- invariant !pr_placement"
        if mode == "backward"
        else "-- specification AG !pr_placement"
    )
    marks = ["START108_target", "END108_target"]
    if any(text.count(m) != 1 for m in marks):
        return "unknown"
    if re.search(
        r"(?im)\b(?:unknown command|syntax error|fatal|type error|aborting|undefined)\b",
        text,
    ):
        return "unknown"
    left, window, tail = text.partition(marks[0])
    if marks[1] in left:
        return "unknown"
    block = tail.partition(marks[1])[0]
    records = [
        v
        for v in block.splitlines()
        if re.search(r"-- (?:invariant|specification) ", v)
    ]
    if len(records) != 1:
        return "unknown"
    result = re.fullmatch(
        r"\s*(?:NuSMV >\s*)?" + re.escape(prefix) + r"\s+is (true|false)\s*", records[0]
    )
    if not result:
        return "unknown"
    return "unreachable" if result[1] == "true" else "reach"


def tests():
    base = "START108_target\nNuSMV > -- invariant !pr_placement  is true\nNuSMV > END108_target"
    require(
        decode(base, "backward") == "unreachable"
        and decode(base.replace("true", "false"), "backward") == "reach",
        "known",
    )
    require(decode(base, "ctl") == "unknown", "method")
    for v in (
        base + base,
        base.replace("END108_target", ""),
        base.replace("!pr_placement", "!pr_placement_context"),
        base.replace("NuSMV > --", "invalid --"),
        base + "\nTYPE ERROR",
        base.replace("true", "true\n-- invariant !pr_placement is false"),
    ):
        require(decode(v, "backward") == "unknown", "malformed")


def main(d, control):
    tests()
    base = read(d / "grid/rows.json")
    reference = read(control / "retry/bdd/rows.json")
    require(len(base) == 48, "inputs")
    groups = defaultdict(Counter)
    outcome = {}
    for key, r in base.items():
        k, order, method = key.split("-")
        path = d / "grid" / key
        raw = read(path / "record.json")
        log = path / "solver.log"
        require(
            raw["log"] == digest(log) == r["log"]
            and digest(path / "solver.cmd") == raw["recipe"]
            and digest(control / "retry/bdd" / k / "verify.log") == reference[k]["log"],
            "archive",
        )
        require(
            raw["smv"] == read(control / "retry/bdd" / k / "record.json")["smv"],
            "same model",
        )
        status = "unknown"
        if not raw["timeout"] and raw["exit"] == 0 and r["last"] == "END108_target":
            status = decode(log.read_text(), method)
        require(
            status in ("unknown", reference[k]["answer"])
            and r["answer"] in ("unknown", status),
            "mismatch",
        )
        g = groups[order + "-" + method]
        g["cases"] += 1
        g[status] += 1
        g["timeout"] += raw["timeout"]
        g["recovered"] += status != r["answer"]
        outcome[key] = status
    require(
        len(groups) == 4 and all(g["cases"] == 12 for g in groups.values()), "cells"
    )
    emit(
        d / "summary.json",
        dict(
            original=digest(d / "grid/rows.json"),
            reference=digest(control / "retry/bdd/rows.json"),
            results=outcome,
            table=groups,
        ),
    )
    print(groups)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
