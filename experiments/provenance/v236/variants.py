"""Use byte-identical focused queries from the v235 public CLI audit."""

import re
import resource
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v235"))
from run235 import (
    PIN,
    TESTS,
    design,
    encode,
    one,
    read,
    record,
    require,
    run_process,
    sha,
)

LIMIT = 7200
FLAGS = {
    "full": [],
    "full_df": ["-df"],
    "coi": ["-coi"],
    "coi_df": ["-df", "-coi"],
    "count": ["-r"],
}


def recreate(src, k, ref, b):
    base = src / k
    old = one(base, b, ref, 0, True)
    require(old["checks"]["branch"]["answer"] == ref["expected"]["branch"], "source")
    text = (base / "pair.smv").read_text()
    m = read((base / "pair.smv.map.json").read_bytes())
    expr = m["properties"][TESTS["branch"][0]]
    core = "".join(
        line
        for line in text.splitlines(keepends=True)
        if not line.strip().startswith("CTLSPEC NAME ")
    )
    body = (core + "\nCTLSPEC FALSE;\nCTLSPEC " + expr + ";\n").encode()
    log = (base / "branch.log").read_text()
    require(
        "--- decision ---\nNuSMV -dynamic -df -dcx -coi decision.smv\nsha256="
        + sha(body)
        + "\n"
        in log,
        "byte identity",
    )
    return body, expr, ref["expected"]["branch"]


def attempt(d, item, mode, audit):
    raw, expr, expected = item
    cmd = [
        "NuSMV",
        "-dynamic",
        *(["-df"] if "-df" in FLAGS[mode] else []),
        "-dcx",
        *[x for x in FLAGS[mode] if x != "-df"],
        "decision.smv",
    ]
    if mode == "count":
        raw = raw.partition(b"CTLSPEC FALSE;")[0] + b"CTLSPEC FALSE;\n"
    model = d / "decision.smv"
    log = d / "check.log"
    info = d / "run.json"
    if not audit:
        d.mkdir()
        model.write_bytes(raw)
        record(
            info,
            {"command": cmd, "limit": LIMIT, **run_process(cmd, d, log, limit=LIMIT)},
            False,
        )
    r = read(info.read_bytes())
    require(
        model.read_bytes() == raw
        and r["log"] == sha(log.read_bytes())
        and r["limit"] == LIMIT
        and r["command"] == cmd,
        "evidence",
    )
    text = log.read_text(errors="replace")
    r.update(
        model=sha(raw), status="timeout" if r["timeout"] else "unknown", answer=None
    )
    if (
        not r["timeout"]
        and r["exit"] == 0
        and not re.search(r"\b(error|aborting|undefined|fatal)\b", text, re.IGNORECASE)
    ):
        values = re.findall(
            r"^-- specification (.+?)\s+is (true|false)\s*$", text, re.MULTILINE
        )
        if mode == "count":
            lines = [
                s.strip()
                for s in text.splitlines()
                if "reachable states:" in s.lower()
                or "diameter" in s.lower()
                or "system" in s.lower()
                and "states" in s.lower()
            ]
            if lines and values == [("FALSE", "false")]:
                r.update(status="reported", summary=lines)
        else:
            if (
                len(values) == 2
                and dict(values).get("FALSE") == "false"
                and expr in dict(values)
            ):
                r.update(
                    status="ok", answer=dict(values)[expr] == "false", expected=expected
                )
    record(d / "result.json", r, audit)
    return r


def main(src, b, d, end, audit):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    plan = design()
    m = read((src / "meta.json").read_bytes())
    require(
        m
        == {
            "binary": sha(b.read_bytes()),
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
            "registry": PIN,
        }
        and PIN == sha(encode(plan)),
        "pins",
    )
    inputs = {
        k: recreate(src, k, r, b.resolve())
        for k, r in plan.items()
        if k.startswith("14-")
    }
    require(len(inputs) == 4, "size")
    if not audit:
        require(end - time.time() > LIMIT + 60, "time")
        d.mkdir()
    results = {}
    with ThreadPoolExecutor(20) as pool:
        jobs = {
            pool.submit(attempt, d / (k + "-" + mode), r, mode, audit): k + "-" + mode
            for k, r in inputs.items()
            for mode in FLAGS
        }
        for job in as_completed(jobs):
            key = jobs[job]
            r = results[key] = job.result()
            if not audit:
                print(
                    key,
                    r["status"],
                    r["answer"],
                    r["elapsed_ms"],
                    r.get("summary", ""),
                    flush=True,
                )
    record(d / "results.json", results, audit)
    print(
        "n",
        len(results),
        "expected",
        sum(
            r["status"] == "ok" and r["answer"] == r["expected"]
            for r in results.values()
        ),
        "count",
        sum(r["status"] == "reported" for r in results.values()),
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:4]), int(sys.argv[4]), "--audit" in sys.argv)
