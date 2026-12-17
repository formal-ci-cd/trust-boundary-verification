"""Validate full assignments before the last step and the opposite choice at that step."""

import argparse
import re
from collections import Counter
from itertools import zip_longest
from pathlib import Path

from flip import (
    design,
    digest,
    full,
    modified,
    read,
    require,
    selected_stream,
    transitions,
    variables,
    write,
)

PIN = "bd0e2b0ececbb361e18c22a0e2f93168861e076571f81d4f28928ea431804771"


def parse(text, depth, negative):
    raw = text.replace("NuSMV > ", "")
    require(
        re.findall(r"^(START22|RESULT22|END22) *$", raw, re.MULTILINE)
        == ["START22", "RESULT22", "END22"],
        "markers",
    )
    probe, shown = raw.split("RESULT22")
    require(
        not re.search(
            r"error|unknown command|not well typed|aborting|invalid trace|undefined",
            probe,
            re.IGNORECASE,
        ),
        "diagnostic",
    )
    require(probe.count("Trace is stored at 1 index") == 1, "input")
    statuses = re.findall(
        r"^-- executing step (\d+) \.\.\. (ok|failed!) *$", probe, re.MULTILINE
    )
    require(
        [int(i) for i, _ in statuses] == list(range(1, depth + 1)), "transition gap"
    )
    if negative:
        require(
            probe.count("Trace could not be completed.") == 1
            and not "successfully completed" in probe
            and [v for _, v in statuses] == ["ok"] * (depth - 1) + ["failed!"],
            "negative control",
        )
        require("-> State:" not in shown, "unexpected counterexample")
        return None
    require(
        probe.count("Trace was successfully completed.")
        == probe.count("New complete trace is stored at 2 index.")
        == 1
        and all(v == "ok" for _, v in statuses),
        "execution",
    )
    require(
        not re.search(
            r"error|invalid trace|aborting|failed",
            shown.split("-> State:")[0],
            re.IGNORECASE,
        ),
        "missing output",
    )
    require(
        re.findall(r"-> State: (\d+)\.\d+ <-", shown) == ["2"] * (depth + 1),
        "output states",
    )
    return transitions.frames(shown)


def inspect(src, trial, k, task, negative=False):
    m = read(src / "cohort" / k / "model.smv.map.json")
    r = task["event"]
    depth = r["executed_at"]
    [site] = [
        s
        for s in m["opaque_reads"]["sites"]
        if (s["job"], s["step"]) == (r["job"], r["use_step"])
    ]
    row = read(trial / "trial.json")
    require(
        row["key"] == k and row["case"] == task and row["negative"] == negative,
        "context",
    )
    for name, field in (
        ("probe.xml", "xml"),
        ("commands", "commands"),
        ("model.smv", "model"),
        ("result.log", "log"),
    ):
        require(digest(trial / name) == row[field], "hash")
    require(
        row["model"] == task["model"] and row["exit"] == 0 and not row["timeout"],
        "unsuccessful solver",
    )
    require(
        (trial / "commands").read_text().splitlines()
        == [
            "read_model -i model.smv",
            "go_bmc",
            "echo START22",
            "read_trace probe.xml",
            "execute_partial_traces -v -r -e sat",
            "echo RESULT22",
            "show_traces -v -d 2",
            "echo END22",
            "quit -x",
        ],
        "commands",
    )
    trace = parse((trial / "result.log").read_text(errors="replace"), depth, negative)
    domains = variables((trial / "model.smv").read_text())
    expected = modified(
        full(selected_stream(src, k, r), domains, depth), r, site, negative
    )
    data = transitions.xml(trial / "probe.xml")
    observed = full(trace, domains, depth) if not negative else None
    count = 0
    assigned = 0
    for idx, (origin, xml) in enumerate(zip_longest(expected, data)):
        require(origin == xml and origin is not None, "different intervention")
        if negative:
            continue
        tag, n, d = origin
        t2, n2, values = next(observed)
        require(
            (tag, n) == (t2, n2) and all(values[s] == v for s, v in d.items()),
            "solver changed fixed value",
        )
        if idx < 2 * depth:
            require(d == values, "incomplete control")
            assigned += len(values)
        else:
            require(
                values[f"outcome_j{r['job']}_s{r['use_step']}"]
                == (transitions.SUCCESS if r["success"] else transitions.FAILURE),
                "step outcome drift",
            )
        count += 1
    if not negative:
        require(count == 2 * depth + 1 and next(observed, None) is None, "length")
    return {
        "key": k,
        "steps": depth,
        "fixed_values": assigned - 1 if not negative else None,
        "source_choice": r["choice"],
        "success": r["success"],
        "input_sha": row["xml"],
        "log_sha": row["log"],
        "elapsed_ms": row["elapsed_ms"],
        "rss": row["rss_bytes"],
    }


def main(a):
    require(digest(a.work / "selection.json") == PIN, "selection")
    tasks = read(a.work / "selection.json")
    require(design(a.src, a.events) == tasks, "resampling")
    for k in ("free/dev-408", "free/confirm-313"):
        inspect(a.src, a.work / "positive" / k, k, tasks[k])
        inspect(a.src, a.work / "negative" / k, k, tasks[k], True)
    rows = []
    for k, t in tasks.items():
        group = "large" if k == "free/dev-238" else "ordinary"
        if a.small_only and group == "large":
            continue
        rows.append(inspect(a.src, a.work / group / k, k, t))
    summary = {
        "selection": PIN,
        "total": len(rows),
        "prior_choice": Counter(x["source_choice"] for x in rows),
        "success": sum(x["success"] for x in rows),
        "depths": [min(r["steps"] for r in rows), max(r["steps"] for r in rows)],
        "fixed_values": sum(r["fixed_values"] for r in rows),
        "negative_controls": 2,
    }
    a.output.mkdir()
    write(a.output / "records.json", rows)
    write(a.output / "summary.json", summary)
    print(summary)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for arg in ("src", "events", "work", "output"):
        p.add_argument(arg, type=Path)
    p.add_argument("--small-only", action="store_true")
    main(p.parse_args())
