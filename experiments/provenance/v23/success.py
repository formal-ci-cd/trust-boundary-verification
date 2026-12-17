"""Reuse the failed prefixes from v22. Hold both read alternatives to step success."""

import argparse
import sys
from itertools import zip_longest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v22"))
import check
from flip import (
    design,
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

CMD = """read_model -i model.smv
go_bmc
echo START22
read_trace probe.xml
execute_partial_traces -v -r -e sat
echo RESULT22
show_traces -v -d 2
echo END22
quit -x
"""
CONTROLS = ["free/dev-408", "free/confirm-193"]


def sites(a, k, t):
    src = a.root / "cohort" / k
    require(digest(src / "model.smv") == t["model"], "model")
    m = read(src / "model.smv.map.json")
    r = t["event"]
    [s] = [
        x
        for x in m["opaque_reads"]["sites"]
        if (x["job"], x["step"]) == (r["job"], r["use_step"])
    ]
    return src / "model.smv", s


def edit(a, k, t, reading, negative, site, domains):
    r = t["event"]
    h = r["executed_at"]
    j, s = r["job"], r["use_step"]
    seen, other = site["shared_read"], site["shared_not_read"]
    outcome = f"outcome_j{j}_s{s}"
    require(not r["success"] and r["choice"] in ("read", "decline"), "not a failure")
    for i, (tag, n, values) in enumerate(
        full(selected_stream(a.root, k, r), domains, h)
    ):
        if i == 2 * h - 2:
            require(
                values[f"pc_j{j}"] == f"s{s}"
                and values[seen] == values[other] == "FALSE"
                and values[outcome] == transitions.PENDING,
                "prestate",
            )
        if i == 2 * h - 1:
            require(
                values["actor"] == str(j + 1)
                and values["operation_success"] == "FALSE"
                and values[site["choice"]] == str(r["choice"] == "read").upper(),
                "source inputs",
            )
            values["operation_success"] = str(not negative).upper()
            values[site["choice"]] = str(reading).upper()
        if i == 2 * h:
            require(
                values[outcome] == transitions.FAILURE
                and values[seen] == str(r["choice"] == "read").upper()
                and values[other] == str(r["choice"] == "decline").upper(),
                "source outcome",
            )
            values = {
                seen: str(reading).upper(),
                other: str(not reading).upper(),
                outcome: transitions.SUCCESS,
            }
        yield tag, n, values


def run(d, a, k, t, reading, negative):
    d.mkdir(parents=True)
    model, site = sites(a, k, t)
    (d / "model.smv").symlink_to(model.resolve())
    cmd = d / "commands"
    cmd.write_text(CMD)
    xml = d / "probe.xml"
    save_trace(
        xml,
        edit(a, k, t, reading, negative, site, variables(model.read_text())),
        t["event"]["executed_at"],
    )
    stats = named.run_process(["NuSMV", "-int"], d, d / "result.log", cmd, a.timeout)
    stats.update(
        key=k,
        case=t,
        reading=reading,
        negative=negative,
        model=digest(model),
        xml=digest(xml),
        commands=digest(cmd),
    )
    write(d / "trial.json", stats)
    print(k, reading, negative, stats["exit"], stats["elapsed_ms"], flush=True)


def verify(d, a, k, t, reading, negative):
    model, site = sites(a, k, t)
    data = read(d / "trial.json")
    require(
        (data["key"], data["case"], data["reading"], data["negative"])
        == (k, t, reading, negative),
        "case",
    )
    require(data["exit"] == 0 and not data["timeout"], "unsolved")
    require(
        (d / "commands").read_text() == CMD and data["model"] == t["model"], "recipe"
    )
    for item, name in [
        ("model.smv", "model"),
        ("probe.xml", "xml"),
        ("result.log", "log"),
        ("commands", "commands"),
    ]:
        require(digest(d / item) == data[name], name)
    h = t["event"]["executed_at"]
    frames = check.parse((d / "result.log").read_text(errors="replace"), h, negative)
    domains = variables(model.read_text())
    changes = edit(a, k, t, reading, negative, site, domains)
    xml = transitions.xml(d / "probe.xml")
    trace = None if negative else full(frames, domains, h)
    for i, (expected, supplied) in enumerate(zip_longest(changes, xml)):
        require(expected == supplied and supplied is not None, "query changed")
        if negative:
            continue
        tag, n, row = next(trace)
        require((tag, n) == expected[:2], "step")
        require(all(row[f] == v for f, v in expected[2].items()), "changed assignment")
        require(i == 2 * h or row == expected[2], "incomplete prefix")
    require(i == 2 * h and (negative or next(trace, None) is None), "trace length")
    return data["log"]


def main(a):
    pin = a.prior / "selection.json"
    require(digest(pin) == check.PIN, "v22 source")
    plan = read(pin)
    require(plan == design(a.root, a.events), "event drift")
    tasks = {k: v for k, v in plan.items() if not v["event"]["success"]}
    require(len(tasks) == 26, "failed sample")
    records = {}
    for negative, keys in [(True, CONTROLS), (False, tasks)]:
        for k in keys:
            for reading in [True, False]:
                name = (
                    ("negative" if negative else "main")
                    + ("/read/" if reading else "/decline/")
                    + k
                )
                d = a.out / name
                if not a.audit:
                    run(d, a, k, tasks[k], reading, negative)
                records[name] = verify(d, a, k, tasks[k], reading, negative)
    require(len(records) == 56, "incomplete")
    if not a.audit:
        write(a.out / "verified.json", records)
        return
    require(read(a.out / "verified.json") == records, "evidence drift")
    old = read(a.audit / "records.json")
    require(
        len(old) == len(plan) == len({r["key"] for r in old})
        and all(plan[x["key"]]["event"]["success"] == x["success"] for x in old),
        "v22 evidence",
    )
    events = read(a.events / "events.json")
    report = {
        "pin": check.PIN,
        "inputs": len(plan),
        "prior_success": len(plan) - len(tasks),
        "supplemented": len(tasks),
        "new_positive": len(records) - 2 * len(CONTROLS),
        "negative_controls": 2 * len(CONTROLS),
        "with_no_prior_success": sum(
            not any(r["success"] for r in events[k]) for k in tasks
        ),
        "same_prefix_both_success": len(plan),
    }
    require(a.summary is not None, "summary file")
    write(a.summary, report)
    print(report)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ("root", "events", "prior", "out"):
        p.add_argument(name, type=Path)
    p.add_argument("--audit", type=Path)
    p.add_argument("--summary", type=Path)
    p.add_argument("--timeout", type=int, default=600)
    main(p.parse_args())
