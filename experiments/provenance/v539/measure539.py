"""Assemble the registered controls, probe NuSMV and retain per-setting resource usage."""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from design539 import D, cases, encode, ensure, inputs, key, sha, validate
from log539 import log_values


def read(p):
    return json.loads(p.read_bytes())


def save(p, x):
    with p.open("xb") as f:
        f.write(encode(x))


def timed(path, cmd, tag, env):
    then = time.perf_counter_ns()
    with (
        (path / (tag + ".out")).open("xb") as out,
        (path / (tag + ".err")).open("xb") as err,
    ):
        rc = subprocess.run(
            cmd, cwd=path, env=env, stdout=out, stderr=err, check=False
        ).returncode
    return rc, round((time.perf_counter_ns() - then) / 1e6, 3)


def probe(m, raw, expected):
    jobs = m["ir"]["jobs"]
    ensure([j["id"] for j in jobs] == ["send", "collect"], "job order")
    ids = [o["id"] for o in sorted(m["objects"], key=lambda obj: obj["step"])]
    ensure(len(ids) in (1, 2) and all(o["job"] == 0 for o in m["objects"]), "objects")
    receipts = m["object_receipts"]
    ensure(
        len(receipts) == len(ids)
        and {r["object"] for r in receipts} == set(ids)
        and all((r["job"], r["step"]) == (1, 0) for r in receipts),
        "receipt binding",
    )
    recv = {r["object"]: r["received"] for r in receipts}
    terminal = "(pc_j0 in {done,failed} & pc_j1 in {done,failed,skipped})"
    terms = {
        "sender_failed": "pc_j0 = failed",
        "started": "pc_j1 != skipped",
        "external": "pr_object_restored",
        "boundary": "pr_artifact_boundary",
    }
    for i in range(2):
        terms["stored" + str(i)] = ids[i] if i < len(ids) else "FALSE"
        terms["restored" + str(i)] = recv[ids[i]] if i < len(ids) else "FALSE"
    terms["restored"] = "(" + " | ".join(recv.values()) + ")"
    joint = (
        "("
        + " & ".join(
            ("" if expected[n] else "!") + "(" + x + ")" for n, x in terms.items()
        )
        + ")"
    )
    terms.update(terminal_tuple=joint, different_tuple="!" + joint)
    ensure(terms.keys() == expected.keys(), "field count")
    props = {"p_" + n: "AG !obs_" + n for n in terms}
    core = b"".join(
        line
        for line in raw.splitlines(keepends=True)
        if not line.startswith(b"CTLSPEC NAME ")
    )
    ensure(b"CTLSPEC" not in core, "extra CTL")
    # History bits use their original, unrestricted reachability; other facts are terminal.
    defs = {
        n: x if n in ("external", "boundary") else f"({terminal} & ({x}))"
        for n, x in terms.items()
    }
    return core + (
        "\nDEFINE\n"
        + "".join(f"  obs_{n} := {x};\n" for n, x in defs.items())
        + "".join(f"CTLSPEC NAME {k} := {x};\n" for k, x in props.items())
    ).encode(), props


def answers(doc, log, props, stdout=None):
    ensure(
        doc["status"] in ("completed-with-unknown-coverage", "completed")
        and doc["initial_states_nonempty"]
        is doc["ctl_initial_states_nonempty"]
        is doc["answers_only"]
        is True
        and doc["exit_code"] == 0,
        "incomplete",
    )
    text = log.decode("utf-8")
    raw = log_values(
        text,
        stdout
        if stdout is not None
        else text.partition("--- verification summary ---")[2],
    )
    ensure(type(doc["exit_code"]) is int, "exit type")
    rows = doc["properties"]
    values = {r["expression"]: r["value"] for r in rows}
    ensure(
        raw == values
        and len(values) == len(rows)
        and set(values) == set(props.values())
        and all(type(t) is bool for t in values.values()),
        "answers",
    )
    return {k[2:]: not values[x] for k, x in props.items()}


def trial(root, b, spec, reg, env):
    name = key(*spec)
    path = root / name
    path.mkdir()
    files = inputs(*spec)
    for n, v in files.items():
        ensure(sha(v) == reg["sha"][n], "changed input")
        (path / n).write_bytes(v)
    rc, ms = timed(
        path,
        [
            b,
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--output",
            "pair.smv",
        ],
        "compile",
        env,
    )
    perf = {"compile_ms": ms}
    if rc:
        return {
            "status": "rejected",
            "code": rc,
            "log": sha((path / "compile.err").read_bytes()),
        }, perf
    raw = (path / "pair.smv").read_bytes()
    m = read(path / "pair.smv.map.json")
    model, props = probe(m, raw, reg["expected"])
    row = {
        "smv": sha(raw),
        "probe": sha(model),
        "variables": len(m["variables"]),
        "objects": len(m["objects"]),
        "diagnostics": sorted({r["code"] for r in m["ir"]["diagnostics"]}),
    }
    (path / "probe.smv").write_bytes(model)
    save(
        path / "probe.smv.map.json",
        {**m, "properties": props, "primary_property": "p_boundary"},
    )
    rc, ms = timed(
        path,
        [
            b,
            "verify",
            "probe.smv",
            "--dependency-order",
            "--answers-only",
            "--timeout",
            "60",
            "--log",
            "solver.log",
        ],
        "verify",
        {**env, "RSS_FILE": str(path / "rss.jsonl")},
    )
    perf["verify_ms"] = ms
    if (path / "rss.jsonl").exists():
        perf["solver"] = [
            json.loads(s) for s in (path / "rss.jsonl").read_text().splitlines()
        ]
    if rc:
        row.update(status="unknown", code=rc)
        return row, perf
    doc = read(path / "verify.out")
    row.update(
        status=doc["status"],
        reach=answers(
            doc,
            (path / "solver.log").read_bytes(),
            props,
            (path / "verify.out").read_text(),
        ),
    )
    return row, perf


def run(root, b, track):
    reg = validate()
    root = root.resolve()
    root.mkdir()
    solver = Path(shutil.which("NuSMV")).resolve()
    env = dict(os.environ)
    if track:
        p = root / "NuSMV"
        p.write_bytes(
            ("#!" + sys.executable + "\n").encode() + (D / "rss539.py").read_bytes()
        )
        p.chmod(0o700)
        env.update(PATH=str(root) + os.pathsep + env["PATH"], REAL_SOLVER=str(solver))
    rows = {}
    perf = {}
    for spec in cases():
        k = key(*spec)
        rows[k], perf[k] = trial(root, b, spec, reg[k], env)
        if len(rows) % 48 == 0:
            print(len(rows), rows[k]["status"], flush=True)
    save(
        root / "measure.json",
        {
            "compiler": sha(b.read_bytes()),
            "solver": sha(solver.read_bytes()),
            "registration": sha((D / "frozen.json").read_bytes()),
            "rows": rows,
        },
    )
    save(root / "timings.json", perf)


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]).resolve(), sys.argv[3:] == ["--rss"])
