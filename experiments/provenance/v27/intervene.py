"""Fix every input except one in an archived positive trace. Check only neutral provenance."""

import argparse
import sys
from itertools import zip_longest
from pathlib import Path

for module in ("v18", "v23", "v25"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / module))
from cohort import digest, read, require, write
from sensitivity import trial
from success import CMD, check, full, named, save_trace, transitions, variables


def locate(a):
    src = a.out / a.flow / "free/dev-238"
    d = a.out / "evidence" / a.flow / "free/dev-238/0/explicit"
    require(
        trial(argparse.Namespace(out=a.out, audit=True), a.flow, "dev-238", "free")[
            "answer"
        ]
        == "reach",
        "no positive trace",
    )
    return identify(src, d, a.flow)


def identify(src, d, flow):
    m = read(src / "model.smv.map.json")
    trace = list(transitions.xml(d / "trace.xml"))
    states = [z for t, n, z in trace if t == "state"]
    inputs = [{}] + [z for t, n, z in trace if t == "input"]
    depth = len(states) - 1
    [reader] = [
        site
        for site in m["received_reads"]["explicit"]
        if states[-1][site["shared_read"]] == "TRUE"
    ]
    observed = reader["shared_read"]
    require(all(z[observed] == "FALSE" for z in states[:-1]), "earlier read")
    [use] = [s for s in m["use_sites"] if s["symbol"] == reader["site"]]
    j = use["job"]
    actor = str(j + 1)
    pc = f"pc_j{j}"
    path = f"file_j{j}_v" + use["file"].encode().hex()
    shared = path + "_shared"
    require(
        inputs[depth]["actor"] == actor
        and states[-2][pc] == f"s{use['step']}"
        and states[-2][path] == states[-2][shared] == "TRUE",
        "reader",
    )
    steps = {"s" + str(z["step"]) for z in m["opaque_reads"]["sites"] if z["job"] == j}
    write_at = max(
        i
        for i, x in enumerate(inputs[:-1])
        if i
        and x["actor"] == actor
        and x["write_" + path] == "create_file"
        and states[i - 1][pc] in steps
        and states[i][shared] == "TRUE"
        and states[i - 1][shared] == "FALSE"
    )
    choice = f"may_read_j{j}"
    bit = "depends_" + path if flow == "per-output" else choice
    require(inputs[write_at][bit] == inputs[write_at][choice] == "TRUE", "source bit")
    require(
        all(s[shared] == s[path] == "TRUE" for s in states[write_at:-1]),
        "no continuous history",
    )
    require(
        any(
            states[write_at - 1][o["received"]] == "TRUE"
            for o in m["object_receipts"]
            if o["job"] == j
        ),
        "receipt",
    )
    return (
        src,
        trace,
        {
            "depth": depth,
            "write_at": write_at,
            "path": path,
            "shared": shared,
            "bit": bit,
            "observed": observed,
        },
    )


def modified(trace, p):
    for t, n, values in trace:
        new = values.copy()
        if t == "input" and n == p["write_at"] + 1:
            new[p["bit"]] = "FALSE"
        if t == "state" and n > p["write_at"]:
            new = {
                k: v
                for k, v in values.items()
                if k.startswith(("pc_j", "outcome_j")) or k == p["path"]
            }
            new[p["observed"]] = "FALSE"
            new[p["shared"]] = "FALSE"
        yield t, n, new


def main(a):
    execute(a, locate(a))


def execute(a, case):
    src, trace, p = case
    depth = p["depth"]
    dest = a.dest / a.flow
    if not a.audit:
        dest.mkdir()
        (dest / "model.smv").symlink_to((src / "model.smv").resolve())
        save_trace(dest / "probe.xml", modified(trace, p), depth)
        (dest / "commands").write_text(CMD)
        print(a.flow, depth, p["write_at"], flush=True)
        if a.dry:
            return
        row = named.run_process(
            ["NuSMV", "-int"], dest, dest / "result.log", dest / "commands", a.timeout
        )
        row.update(base=digest(dest / "model.smv"), xml=digest(dest / "probe.xml"))
        write(dest / "run.json", row)
    row = read(dest / "run.json")
    require(not row["timeout"] and row["exit"] == 0, "incomplete")
    require(
        row["base"] == digest(src / "model.smv") == digest(dest / "model.smv")
        and row["xml"] == digest(dest / "probe.xml")
        and row["log"] == digest(dest / "result.log")
        and (dest / "commands").read_text() == CMD,
        "evidence drift",
    )
    frames = check.parse(
        (dest / "result.log").read_text(errors="replace"), depth, False
    )
    answer = full(frames, variables((src / "model.smv").read_text()), depth)
    delta = []
    changed = []
    nfixed = 0
    for expected, xml, base, got in zip_longest(
        modified(trace, p), transitions.xml(dest / "probe.xml"), trace, answer
    ):
        require(expected == xml and expected[:2] == got[:2] == base[:2], "frame")
        require(all(got[2][k] == v for k, v in xml[2].items()), "fixed")
        t, n, values = base
        require(got[2].keys() == values.keys(), "domains")
        changed_vars = {k for k in values if got[2][k] != values[k]}
        if t == "input":
            delta.extend((n - 1, k) for k in changed_vars)
            nfixed += len(values) - len(changed_vars)
        elif n <= p["write_at"]:
            require(not changed_vars, "changed prefix")
        else:
            changed.append(len(changed_vars))
    require(
        delta == [(p["write_at"], p["bit"])] and got[2][p["observed"]] == "FALSE",
        "not a single-bit intervention",
    )
    report = {
        "flow": a.flow,
        "transitions": depth,
        "changed_at": p["write_at"],
        "changed_inputs": len(delta),
        "unchanged_inputs": nfixed,
        "changed_state_fields": changed,
        "observed_before": True,
        "observed_after": False,
        "same_pc_outcomes_and_presence": True,
        "time_ms": row["elapsed_ms"],
        "rss_bytes": row["rss_bytes"],
    }
    if not a.audit:
        write(dest / "summary.json", report)
    require(report == read(dest / "summary.json"), "summary drift")
    print(report)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    p.add_argument("dest", type=Path)
    p.add_argument("flow", choices=["all", "per-output"])
    p.add_argument("--audit", action="store_true")
    p.add_argument("--dry", action="store_true")
    p.add_argument("--timeout", type=int, default=4150)
    main(p.parse_args())
