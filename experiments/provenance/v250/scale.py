"""Measure policy-specific and unscoped questions on identical two-reader models."""

import re
import resource
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from design250 import PROPS, design, encode, inputs, require, sha
from run235 import read, record, run_process

PIN = "c2c3dc4ea9cd19db0a8a5745dc844f0c98a3d509560eea4743b31de48f5e7560"
LIMIT = 5700


def call(d, args, tag, limit, audit):
    dest = d / (tag + ".out")
    f = d / (tag + ".json")
    if not audit:
        record(
            f,
            {
                "args": args,
                "limit": limit,
                **run_process(args, d, dest, limit=limit + 15),
            },
            False,
        )
    row = read(f.read_bytes())
    require(
        row["args"] == args
        and row["limit"] == limit
        and row["log"] == sha(dest.read_bytes()),
        "stamp",
    )
    return row


def build(d, b, r, audit, *, generate=inputs, receipt_count=2):
    if not audit:
        d.mkdir()
        for n, data in generate(*r["args"]).items():
            (d / n).write_bytes(data)
    require(
        all(sha((d / n).read_bytes()) == v for n, v in r["sha"].items()), "registry"
    )
    args = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--trace-run-pair",
        "0:1",
        "--trace-pr-placement",
        "outcomes",
        "--disable-cancel-input",
        "--output",
        "pair.smv",
    ]
    info = call(d, args, "build", 90, audit)
    require(info["exit"] == 0 and not info["timeout"], "compile")
    raw = (d / "pair.smv").read_bytes()
    blob = (d / "pair.smv.map.json").read_bytes()
    m = read(blob)
    q = m["run_pair"]["denied_artifact_route"]
    require(
        q["rule"] == read((d / "settings.json").read_bytes())["denied_artifact_route"]
        and m["primary_property"] == PROPS["receipt"]
        and m["require_artifact_selection"]
        and m["disable_cancel_input"],
        "policy",
    )
    jobs = m["ir"]["jobs"]
    require(
        len(jobs) == r["args"][0] + 2
        and len(m["object_receipts"]) == receipt_count
        and [x["code"] for x in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "shape",
    )
    [o] = [v for v in m["objects"] if v["id"] == q["object"]]
    [rc] = [v for v in m["object_receipts"] if v["received"] == q["received"]]
    require(
        o["name"] == q["rule"]["name"]
        and o["step"] == 1
        and jobs[o["job"]]["id"] == q["rule"]["from_job"]
        and rc["object"] == o["id"]
        and rc["step"] == 0
        and jobs[rc["job"]]["id"] == q["rule"]["to_job"],
        "binding",
    )
    return {
        "model": sha(raw),
        "map": sha(blob),
        "compile_ms": info["elapsed_ms"],
        "variables": len(m["variables"]),
        "checks": {},
    }, m["properties"]


def check(d, b, base, expr, name, end, audit, *, properties=PROPS, cap=LIMIT):
    if audit:
        limit = read((d / (name + ".json")).read_bytes())["limit"]
    else:
        limit = min(cap, int(end - time.time() - 40))
    require(0 < limit <= cap, "budget")
    log = d / (name + ".log")
    args = [
        str(b),
        "verify",
        "pair.smv",
        "--ctl-decision",
        properties[name],
        "--ctl-forward",
        "--log",
        log.name,
        "--timeout",
        str(limit),
    ]
    row = call(d, args, name, limit, audit)
    text = log.read_text(errors="replace")
    out = {
        k: row[k]
        for k in ["limit", "cpu_ms", "elapsed_ms", "rss_bytes", "exit", "timeout"]
    }
    out.update(
        answer=None,
        log=sha(log.read_bytes()),
        status="outer-timeout" if row["timeout"] else "unknown",
    )
    head, mark, tail = text.rpartition("--- CTL decision ---\n")
    if not mark:
        require(row["exit"] != 0, "missing report")
        return out
    v = read(tail.encode())
    require(
        v["model_sha256"] == base["model"]
        and v["map_sha256"] == base["map"]
        and v["property"] == properties[name]
        and v["expression"] == expr
        and v["ctl_forward"],
        "trace",
    )
    out.update(status=v["status"], domain=v["domain_seconds"], query=v["query_seconds"])
    if row["exit"] != 0 or row["timeout"]:
        require(v["formula_value"] is None, "incomplete verdict")
        return out
    require(
        read((d / (name + ".out")).read_bytes()) == v
        and v["status"] == "completed-with-unknown-coverage"
        and type(v["formula_value"]) is bool
        and all(
            v[k] is True
            for k in ["initial_states_nonempty", "ctl_initial_states_nonempty", "total"]
        ),
        "preconditions",
    )
    answers = re.findall(
        r"^-- specification (.+?)\s+is (true|false)\s*$", head, re.MULTILINE
    )
    require(
        "NuSMV -dynamic -dcx -coi decision.smv" in head
        and sorted(answers)
        == sorted([("FALSE", "false")] * 2 + [(expr, str(v["formula_value"]).lower())]),
        "raw",
    )
    out["answer"] = not v["formula_value"]
    return out


def main(d, b, end, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = design()
    require(sha(encode(ref)) == PIN, "frozen")
    if not audit:
        d.mkdir()

    def stamp():
        return {
            "binary": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
            "design": PIN,
        }

    meta = stamp()
    record(d / "meta.json", meta, audit)
    rows = {}
    props = {}
    for k, r in ref.items():
        rows[k], props[k] = build(d / k, b.resolve(), r, audit)
    with ThreadPoolExecutor(30) as pool:
        tasks = {
            pool.submit(
                check, d / k, b.resolve(), rows[k], props[k][tag], name, end, audit
            ): (k, name)
            for k in ref
            for name, tag in PROPS.items()
        }
        for f in as_completed(tasks):
            k, t = tasks[f]
            v = rows[k]["checks"][t] = f.result()
            if not audit:
                print(k, t, v["status"], v["answer"], v["elapsed_ms"], flush=True)
    require(stamp() == meta, "tools")
    record(d / "results.json", rows, audit)
    print(
        "queries",
        len(tasks),
        "matched",
        sum(
            v["answer"] == ref[k]["expected"][t]
            for k, r in rows.items()
            for t, v in r["checks"].items()
        ),
        "unknown",
        sum(v["answer"] is None for r in rows.values() for v in r["checks"].values()),
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]), "--audit" in sys.argv)
