"""Swap only the variable order of the initial domain check on synthetic models."""

import re
import resource
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v290"), str(V / "v276")]
from run276 import run_process
from single290 import TARGETS, dump, read, require, sha


def run(d, key, blob, args, end, audit):
    model = d / (key + ".smv")
    meta = d / (key + ".json")
    log = d / (key + ".log")
    cmd = ["NuSMV", *args, model.name]
    if not audit:
        model.write_bytes(blob)
        cap = max(0, int(end - time.time()))
        record = {"model": sha(blob), "limit": cap, "args": cmd}
        if cap:
            record.update(run_process(cmd, d, log, limit=cap))
        dump(meta, record)
    r = read(meta.read_bytes())
    require(
        model.read_bytes() == blob and r["args"] == cmd and r["model"] == sha(blob), key
    )
    if not r["limit"]:
        require(not log.exists(), key)
        return r, None
    raw = log.read_bytes()
    require(sha(raw) == r["log"], key)
    if r["timeout"] or r["exit"]:
        return r, None
    body = raw.decode()
    require(
        not re.search(r"\b(error|undefined|fatal|aborting)\b", body, re.IGNORECASE),
        "diag",
    )
    return r, body


def one(d, base, k, r, name, cutoff, audit):
    end = min(time.time() + 5400, cutoff)
    if not audit:
        d.mkdir()
    source = base / k
    model = (source / "pair.smv").read_bytes()
    order = (source / "byjob.ord").read_bytes()
    require(sha(model) == r["model"] and sha(order) == r["order"], k)
    if not audit:
        (d / "byjob.ord").write_bytes(order)
    require((d / "byjob.ord").read_bytes() == order, "order")
    props = read((source / "pair.smv.map.json").read_bytes())["properties"]
    target = props[name]
    require(model.count(f"CTLSPEC NAME {name} := {target};\n".encode()) == 1, name)
    core = b"".join(
        l
        for l in model.splitlines(keepends=True)
        if not l.strip().startswith(b"CTLSPEC NAME ")
    )
    require(b"CTLSPEC" not in core and b"INVARSPEC" not in core, "core")
    domain = core + b"\nINVARSPEC FALSE;\nCTLSPEC FALSE;\n"
    query = core + b"\nCTLSPEC FALSE;\nCTLSPEC " + target.encode() + b";\n"
    a, t = run(
        d, "domain", domain, ["-i", "byjob.ord", "-df", "-dcx", "-ctt"], end, audit
    )
    out = {"domain": a, "model": r["model"], "order": r["order"]}
    if t is None:
        return {**out, "unknown": "domain"}
    require(
        t.count("The transition relation is total: No deadlock state exists") == 1
        and re.findall(
            r"^-- (?:invariant|specification) (.+?)\s+is (true|false)\s*$",
            t,
            re.MULTILINE,
        )
        == [("FALSE", "false")] * 2
        and t.count("-- invariant ") == t.count("-- specification ") == 1,
        k,
    )
    b, t = run(d, "decision", query, ["-dynamic", "-dcx", "-coi"], end, audit)
    out["decision"] = b
    if t is None:
        return {**out, "unknown": "decision"}
    answers = re.findall(
        r"^-- specification (.+?)\s+is (true|false)\s*$", t, re.MULTILINE
    )
    require(
        len(answers) == 2 and ("FALSE", "false") in answers and target in dict(answers),
        k,
    )
    return {**out, "reachable": dict(answers)[target] == "false"}


def main(d, base, cutoff, audit, pilot):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    prior = read((V / "v276/results.json").read_bytes())
    solver = Path(shutil.which("NuSMV"))
    require(sha(solver.read_bytes()) == prior["meta"]["solver"], "solver")
    ref = prior["rows"]
    keys = [k for k, r in ref.items() if r["dynamic"].get("unknown") == "timeout"]
    require(len(keys) == 8, "panel")
    if pilot:
        keys = ["01-wide-K", "01-wide-R"]
    if not audit:
        d.mkdir()
    rows = {k: {} for k in keys}
    with ThreadPoolExecutor(16) as pool:
        jobs = {
            pool.submit(
                one, d / (k + "-" + name), base, k, ref[k], name, cutoff, audit
            ): (k, name)
            for k in keys
            for name in TARGETS
        }
        for job in as_completed(jobs):
            k, name = jobs[job]
            v = rows[k][name] = job.result()
            print(
                k,
                name,
                v.get("unknown", v.get("reachable")),
                v["domain"].get("elapsed_ms"),
                v.get("decision", {}).get("elapsed_ms"),
                flush=True,
            )
    p = d / "results.json"
    if not audit:
        dump(p, rows)
    require(
        read(p.read_bytes()) == rows
        and sha(solver.read_bytes()) == prior["meta"]["solver"],
        "output",
    )
    for k, dct in rows.items():
        for name, v in dct.items():
            if "unknown" in v:
                require(not pilot, k)
            else:
                require(
                    v["reachable"] == ref[k]["grouped"]["answers"][TARGETS[name]],
                    (k, name),
                )


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]),
        int(sys.argv[3]),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
