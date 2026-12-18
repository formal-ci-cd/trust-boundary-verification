"""Counterfactual scheduler inputs on archived, neutral prefixes. No workflow execution."""

import argparse
import sys
from collections import Counter
from itertools import zip_longest
from pathlib import Path

for module in ("v18", "v23"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / module))
from cohort import compile_one
from success import (
    CMD,
    check,
    digest,
    full,
    named,
    read,
    require,
    save_trace,
    selected_stream,
    transitions,
    variables,
    write,
)


def design(root):
    eligible = read(root / "overall/availability.json")
    events = read(root / "final-transitions/events.json")
    result = {}
    for k, c in eligible.items():
        if (
            not k.startswith("free/")
            or c["receipt"]["answer"] != "reach"
            or c["choice"]["answer"] != "unreachable"
        ):
            continue
        require(
            c["decline"]["answer"] == "unreachable"
            and all(x["choice"] == "missing" for x in events[k]),
            k,
        )
        result[k] = min(
            events[k], key=lambda r: (r["executed_at"], r["source"], r["job"])
        )
    require(len(result) == 15, "denominator")
    return result


def extension(new, old):
    pos = 0
    for row in new:
        if pos < len(old) and row == old[pos]:
            pos += 1
        else:
            require("window_" in row or row == "  esac;", "altered model")
    require(pos == len(old), "lost definition")


def model(a, k, r):
    d = a.output / k
    src = a.root / "cohort" / k
    if not a.audit:
        row = compile_one(
            a.binary.resolve(),
            d.parent,
            src / "input.yml",
            d.name,
            ["--trace-receipt-windows"],
        )
        write(d / "compile.json", row)
    row = read(d / "compile.json")
    require(
        row["flat"]
        and row["input"] == digest(src / "input.yml") == digest(d / "input.yml")
        and row["model"] == digest(d / "model.smv")
        and row["mapping"] == digest(d / "model.smv.map.json"),
        k,
    )
    original = (src / "model.smv").read_text()
    altered = (d / "model.smv").read_text()
    extension(altered.splitlines(), original.splitlines())
    dom = variables(original)
    new = variables(altered)
    flags = new["state"] - dom["state"]
    require(
        new["input"] == dom["input"]
        and all(f.startswith("receipt_window_") for f in flags),
        "instrumentation",
    )
    m = read(d / "model.smv.map.json")
    [site] = [
        x
        for x in m["receipt_windows"]
        if (x["job"], x["step"]) == (r["job"], r["use_step"])
    ]
    return dom, new, flags, site


def query(a, k, r, dom, flags, site, allow):
    h = r["executed_at"]
    j = r["job"]
    for i, (tag, n, row) in enumerate(full(selected_stream(a.root, k, r), dom, h)):
        if i == 2 * h - 2:
            require(row[f"pc_j{j}"] == f"s{r['use_step']}", "prestate")
            for t in range(r["received"] + 1, r["use_step"]):
                require(
                    row[f"outcome_j{j}_s{t}"] == "v736b6970706564",
                    "intervening execution",
                )
        if tag == "state":
            row.update(dict.fromkeys(sorted(flags), "FALSE"))
        if i == 2 * h - 1:
            require(row["actor"] == str(j + 1), "actor")
            row[site["choice"]] = str(allow).upper()
        if i == 2 * h:
            row = dict.fromkeys(sorted(flags), "FALSE")
            side = "allow" if allow else "deny"
            row["receipt_window_skip_only_" + side] = "TRUE"
            if r["received"] + 1 == r["use_step"]:
                row["receipt_window_adjacent_" + side] = "TRUE"
            require(row.keys() == flags, "no flag")
        yield tag, n, row


def trial(a, k, r, info, allow):
    dom, new, flags, site = info
    h = r["executed_at"]
    src = a.output / k
    d = src / ("allow" if allow else "deny")
    if not a.audit:
        d.mkdir()
        (d / "model.smv").symlink_to((src / "model.smv").resolve())
        save_trace(d / "probe.xml", query(a, k, r, dom, flags, site, allow), h)
        (d / "commands").write_text(CMD)
        result = named.run_process(
            ["NuSMV", "-int"], d, d / "result.log", d / "commands", a.timeout
        )
        result.update(
            model=digest(d / "model.smv"),
            xml=digest(d / "probe.xml"),
            event=r,
            allow=allow,
        )
        write(d / "run.json", result)
    run = read(d / "run.json")
    require(
        run["exit"] == 0
        and not run["timeout"]
        and run["event"] == r
        and run["allow"] == allow,
        k + " incomplete",
    )
    require(
        run["model"] == digest(d / "model.smv") == digest(src / "model.smv")
        and run["log"] == digest(d / "result.log")
        and run["xml"] == digest(d / "probe.xml")
        and (d / "commands").read_text() == CMD,
        "evidence",
    )
    trace = full(
        check.parse((d / "result.log").read_text(errors="replace"), h, False), new, h
    )
    actual = transitions.xml(d / "probe.xml")
    for i, (expected, xml, observed) in enumerate(
        zip_longest(query(a, k, r, dom, flags, site, allow), actual, trace)
    ):
        require(
            expected == xml and observed is not None and observed[:2] == xml[:2],
            "trace",
        )
        v = observed[2]
        require(all(v[x] == y for x, y in xml[2].items()), "fixed values")
        if i < 2 * h:
            require(v == xml[2], "partial")
    require(
        i == 2 * h
        and v[f"outcome_j{r['job']}_s{r['use_step']}"]
        == (transitions.SUCCESS if r["success"] else transitions.FAILURE),
        "end",
    )
    return run["log"]


def main(a):
    if not a.audit:
        a.output.mkdir()
        (a.output / "free").mkdir()
    plan = design(a.root)
    records = {}
    counts = Counter()
    for k, r in plan.items():
        info = model(a, k, r)
        records[k] = [trial(a, k, r, info, option) for option in [True, False]]
        gap = r["use_step"] - r["received"] - 1
        counts["through_skips"] += 1
        counts["adjacent"] += int(gap == 0)
        counts["step_success"] += int(r["success"])
        print(k, gap, flush=True)
    out = {
        "cases": len(plan),
        "paths": 2 * len(plan),
        "counts": dict(counts),
        "binary": digest(a.binary),
    }
    if a.audit:
        require(
            read(a.output / "summary.json") == out
            and read(a.output / "records.json") == records,
            "drift",
        )
    else:
        write(a.output / "summary.json", out)
        write(a.output / "records.json", records)
    print(out)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for arg in ["binary", "root", "output"]:
        p.add_argument(arg, type=Path)
    p.add_argument("--timeout", type=int, default=360)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
