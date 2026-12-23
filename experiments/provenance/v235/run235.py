"""Measure public single-formula decisions for two shapes at a fixed job count."""

import re
import resource
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from scaling235 import V, build, design, encode, require, sha

sys.path[:0] = [str(V / "v6"), str(V / "v165")]
from panel import dump, read
from study import run_process

PIN = "8fb3ab15c32e6d373ec469a82db4d9013d787c51e20b94c01fab58c04de74569"
TESTS = {
    "receipt": ("no_pr_object_restored", 3600),
    "branch": ("no_pr_outcome_saved_branch", 14400),
}


def record(p, x, audit):
    if not audit:
        dump(p, x)
    require(read(p.read_bytes()) == x, p)


def one(d, b, r, end, audit, forward=False):
    if not audit:
        d.mkdir()
        for n, v in build(*r["args"]).items():
            (d / n).write_bytes(v)
    require(all(sha((d / n).read_bytes()) == v for n, v in r["sha"].items()), "inputs")

    def call(tag, args, limit):
        out = d / (tag + ".out")
        meta = d / (tag + ".json")
        if not audit:
            dump(
                meta,
                {
                    "args": args,
                    "limit": limit,
                    **run_process(args, d, out, limit=limit + 15),
                },
            )
        entry = read(meta.read_bytes())
        require(
            entry["args"] == args
            and entry["limit"] == limit
            and entry["log"] == sha(out.read_bytes()),
            "stamp",
        )
        return entry

    comp = [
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
    c = call("build", comp, 90)
    require(c["exit"] == 0 and not c["timeout"], "build")
    raw = (d / "pair.smv").read_bytes()
    info = (d / "pair.smv.map.json").read_bytes()
    m = read(info)
    require(
        m["disable_cancel_input"]
        and m["require_artifact_selection"]
        and len(m["ir"]["jobs"]) == r["args"][0] + 1
        and len(m["object_receipts"]) == 1
        and [x["code"] for x in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "shape",
    )
    row = {
        "smv": sha(raw),
        "map": sha(info),
        "compile_ms": c["elapsed_ms"],
        "variables": len(m["variables"]),
        "checks": {},
    }
    for name, (prop, limit) in TESTS.items():
        if audit:
            limit = read((d / (name + ".json")).read_bytes())["limit"]
            require(0 < limit <= TESTS[name][1], "time")
        else:
            limit = min(limit, int(end - time.time() - 40))
            require(limit > 0, "budget")
        path = d / (name + ".log")
        cmd = [
            str(b),
            "verify",
            "pair.smv",
            "--ctl-decision",
            prop,
            "--timeout",
            str(limit),
            "--log",
            path.name,
        ]
        if forward:
            cmd.append("--ctl-forward")
        entry = call(name, cmd, limit)
        text = path.read_text(errors="replace")
        result = {
            k: entry[k]
            for k in ("timeout", "exit", "limit", "elapsed_ms", "rss_bytes", "cpu_ms")
        }
        result.update(answer=None, log=sha(path.read_bytes()), stdout=entry["log"])
        row["checks"][name] = result
        if entry["timeout"]:
            result.update(status="outer-timeout")
            continue
        before, mark, last = text.rpartition("--- CTL decision ---\n")
        if not mark:
            require(entry["exit"] != 0, "incomplete")
            result.update(status="incomplete")
            continue
        rep = read(last.encode())
        require(
            rep["model_sha256"] == row["smv"]
            and rep["map_sha256"] == row["map"]
            and rep["property"] == prop
            and rep["expression"] == m["properties"][prop],
            "bind",
        )
        result.update(
            status=rep["status"],
            domain=rep["domain_seconds"],
            query=rep["query_seconds"],
        )
        if entry["exit"] != 0:
            require(rep["formula_value"] is None, "unexpected verdict")
            continue
        require(
            read((d / (name + ".out")).read_bytes()) == rep
            and rep["status"] == "completed-with-unknown-coverage"
            and rep["diagnostics"] == m["ir"]["diagnostics"],
            "report",
        )
        require(
            all(
                rep[t] is True
                for t in (
                    "total",
                    "initial_states_nonempty",
                    "ctl_initial_states_nonempty",
                )
            )
            and type(rep["formula_value"]) is bool,
            "domain",
        )
        a = re.findall(
            r"^-- specification (.+?)\s+is (true|false)\s*$", before, re.MULTILINE
        )
        require(
            sorted(a)
            == sorted(
                [
                    ("FALSE", "false"),
                    ("FALSE", "false"),
                    (rep["expression"], str(rep["formula_value"]).lower()),
                ]
            ),
            "raw",
        )
        flags = "-dynamic -dcx -coi" if forward else "-dynamic -df -dcx -coi"
        require(
            f"NuSMV {flags} decision.smv" in before
            and "NuSMV -dynamic -df -dcx -ctt domain.smv" in before
            and rep.get("ctl_forward", False) is forward,
            "settings",
        )
        result["answer"] = not rep["formula_value"]
        if not audit:
            print(d.name, name, result["answer"], entry["elapsed_ms"], flush=True)
    record(d / "row.json", row, audit)
    return row


def main(d, b, end, audit, forward=False):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = design()
    require(sha(encode(ref)) == PIN, "registry")
    if not audit:
        d.mkdir()

    def meta():
        return {
            "binary": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
            "registry": PIN,
        }

    stamp = meta()
    record(d / "meta.json", stamp, audit)
    rows = {}
    with ThreadPoolExecutor(16) as pool:
        tasks = {
            pool.submit(one, d / k, b.resolve(), r, end, audit, forward): k
            for k, r in ref.items()
        }
        for job in as_completed(tasks):
            rows[tasks[job]] = job.result()
    require(stamp == meta(), "identity")
    record(d / "results.json", rows, audit)
    print(
        "runs",
        len(rows),
        "matches",
        sum(
            v["answer"] == ref[k]["expected"][n]
            for k, r in rows.items()
            for n, v in r["checks"].items()
        ),
        "unknown",
        sum(v["answer"] is None for r in rows.values() for v in r["checks"].values()),
    )


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        int(sys.argv[3]),
        "--audit" in sys.argv,
        "--forward" in sys.argv,
    )
