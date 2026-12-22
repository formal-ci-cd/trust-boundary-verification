"""Measure CTL queries on closed paired synthetic workflows only."""

import argparse
import json
import re
import resource
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v181"), str(V / "v111")]
from design181 import digest, dump, generate, need
from totality import check, named, reduce_model


def read(p):
    def unique(items):
        need(len(items) == len(dict(items)), "duplicate")
        return dict(items)

    return json.loads(p.read_bytes(), object_pairs_hook=unique)


def sha(p):
    return digest(p.read_bytes())


def inputs(case, where, n):
    f = generate(
        "topic",
        case == "blocked",
        {"blocked": "failure", "both": "either", "split": "success"}[case],
        True,
        "free",
    )
    folder = "source.yml" if where == "source" else "reader.yml"
    marker = (
        b"      - run: echo revision"
        if where == "source"
        else b"      - uses: actions/download-artifact"
    )
    need(f[folder].count(marker) == 1, "step")
    f[folder] = f[folder].replace(marker, b"      - run: echo waiting\n" * n + marker)
    return f


def design(sizes):
    result = {}
    for n in sizes:
        need(0 <= n <= 252, "size")
        for where in ["source", "reader"] if n else ["base"]:
            for case in ["both", "split", "blocked"]:
                f = inputs(case, where, n)
                expected = [
                    True,
                    case != "blocked",
                    case != "blocked",
                    case != "blocked",
                    case != "blocked",
                    True,
                    False,
                    case == "both",
                ]
                result[f"{n:03}-{case}-{where}"] = {
                    "args": [case, where, n],
                    "files": {k: digest(v) for k, v in f.items()},
                    "expected": expected,
                }
    return result


def record(path, obj, audit):
    if not audit:
        dump(path, obj)
    need(read(path) == obj, str(path))


def trial(d, cmd, key, timeout, audit, end):
    path = d / (key + ".log")
    meta = d / (key + ".json")
    if not audit:
        need(not end or time.time() + timeout + 5 < end, "outer budget")
        stats = named.run_process(cmd, d, path, limit=timeout)
        dump(meta, {"command": cmd, "limit": timeout, **stats})
    r = read(meta)
    need(
        r["command"] == cmd and r["limit"] == timeout and r["log"] == sha(path),
        "run record",
    )
    return r


def build(d, b, c, audit, end):
    if not audit:
        d.mkdir()
    for name, data in inputs(*c["args"]).items():
        p = d / name
        if not audit:
            p.write_bytes(data)
        need(p.read_bytes() == data and c["files"][name] == digest(data), name)
    cmd = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--step-limit",
        "256",
        "--trace-run-pair",
        "0:1",
        "--trace-pr-placement",
        "generations",
        "--output",
        "pair.smv",
    ]
    r = trial(d, cmd, "compile", 120, audit, end)
    need(r["exit"] == 0 and not r["timeout"], "compile")
    m = read(d / "pair.smv.map.json")
    need(
        [v["code"] for v in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "diagnostics",
    )
    _, where, n = c["args"]
    need(
        [len(j["steps"]) for j in m["ir"]["jobs"]]
        == [4 + (n if where == "source" else 0), 1 + (n if where == "reader" else 0)],
        "length",
    )
    q = m["run_pair"]["artifact_queries"]
    [pair] = q["branches"]
    first, last = pair["earlier_receipt"], pair["later_receipt"]
    for name, s in [(first, 1), (last, 3 + (n if where == "source" else 0))]:
        [o] = [o for o in m["objects"] if o["step"] == s and o["job"] == 0]
        [r0] = [r0 for r0 in m["object_receipts"] if r0["object"] == o["id"]]
        need(
            r0["received"] == name
            and r0["job"] == 1
            and r0["step"] == (n if where == "reader" else 0),
            "site",
        )
    names = [
        "no_" + p
        for p in [
            "pr_object_available",
            "pr_object_restored",
            "pr_object_restored_contents_write",
            q["restored"][first],
            q["restored"][last],
            pair["checkpoint"],
            pair["together"],
        ]
    ] + [pair["no_branch_property"]]
    full = (d / "pair.smv").read_text()
    head, sep, tail = full.partition("CTLSPEC NAME ")
    need(sep and all(x.startswith(sep) for x in (sep + tail).splitlines()), "suffix")
    core = head + "TRANS cancel_job = 0\n"
    props = ["FALSE"] + [m["properties"][name] for name in names]
    for key, values in [("all", props), ("simple", props[:-1]), ("initial", props[:1])]:
        data = core + "".join("CTLSPEC " + v + ";\n" for v in values)
        p = d / (key + ".smv")
        if not audit:
            p.write_text(data)
        need(p.read_text() == data, key)
    # The existing idle check expects the two controls first. Reorder IVAR
    # declarations only for this auxiliary proof, not for measured queries.
    lines = core.splitlines()
    iv, st = lines.index("IVAR"), lines.index("VAR")
    ctrl = ["  actor : 0..2;", "  cancel_job : 0..2;"]
    before = lines[iv + 1 : st]
    after = ctrl + [l for l in before if l not in ctrl]
    need(sorted(before) == sorted(after), "controls")
    lines[iv + 1 : st] = after
    idle, nvar = reduce_model("\n".join(lines) + "\n", 2)
    tot = check(d / "idle", idle, audit)
    return props, {
        "compile_ms": r["elapsed_ms"],
        "vars": nvar,
        "states_bits": sum(
            v["kind"] == "VAR" and v["domain"] == "boolean"
            for v in m["variables"].values()
        ),
        "model": sha(d / "pair.smv"),
        "mapping": sha(d / "pair.smv.map.json"),
        "probe": sha(d / "all.smv"),
        "size": (d / "pair.smv").stat().st_size,
        "totality": tot["status"],
    }


def inspect(d, mode, props, limit, audit, end):
    path = {"initial": "initial", "simple": "simple"}.get(mode, "all") + ".smv"
    args = (
        ["NuSMV", "-dynamic", "-dcx"]
        + (["-coi"] if mode in ("coi", "simple") else [])
        + [path]
    )
    r = trial(d, args, mode, limit, audit, end)
    body = (d / (mode + ".log")).read_text(errors="replace")
    answers = re.findall(
        r"^-- specification (.+?)\s+is (true|false)\s*$", body, re.MULTILINE
    )
    labels = (
        props
        if mode not in ("initial", "simple")
        else props[:1]
        if mode == "initial"
        else props[:-1]
    )
    status = "timeout" if r["timeout"] else "invalid"
    values = None
    if (
        r["exit"] == 0
        and not r["timeout"]
        and not re.search(
            r"\b(error|aborting|fatal|undefined|unknown command)\b", body, re.IGNORECASE
        )
        and len(answers) == len(labels)
        and {k for k, v in answers} == set(labels)
    ):
        a = dict(answers)
        status = "ok" if a["FALSE"] == "false" else "empty"
        if status == "ok":
            values = [a[k] == "false" for k in labels[1:]]
    return {
        "status": status,
        "answers": values,
        "ms": r["elapsed_ms"],
        "cpu_ms": r["cpu_ms"],
        "rss": r["rss_bytes"],
        "log": r["log"],
    }


def evaluate(root, b, k, c, audit, limit, end):
    d = root / k
    props, r = build(d, b, c, audit, end)
    modes = (
        ["coi", "simple", "full"]
        if int(r["model"][0], 16) % 2
        else ["full", "simple", "coi"]
    )
    if not audit:
        print("built", k, r["vars"], r["totality"], flush=True)
    for mode in modes:
        r[mode] = inspect(d, mode, props, limit, audit, end)
        if not audit:
            print(
                k,
                mode,
                r[mode]["status"],
                r[mode]["ms"],
                r[mode]["answers"],
                flush=True,
            )
    if r["full"]["status"] != "ok":
        r["initial"] = inspect(d, "initial", props, limit, audit, end)
    good = r.get("initial", r["full"])["status"] == "ok" and r["totality"] == "total"
    r["accepted"] = [x for x in modes if good and r[x]["status"] == "ok"]
    r["mismatch"] = [
        x
        for x in r["accepted"]
        if r[x]["answers"] != c["expected"][: 7 if x == "simple" else 8]
    ]
    record(d / "row.json", r, audit)
    return r


def main(a):
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    p = a.root / "plan.json"
    s = list(map(int, a.sizes.split(",")))
    plan = design(s)
    if a.freeze:
        a.root.mkdir()
        dump(p, plan)
        print(sha(p), len(plan))
        return
    need(sha(p) == a.pin and plan == read(p), "plan")
    binary = a.binary.resolve()
    meta = {
        "binary": sha(binary),
        "solver": sha(Path(shutil.which("NuSMV"))),
        "pin": a.pin,
        "limit": a.limit,
    }
    record(a.root / "metadata.json", meta, a.audit)
    results = {}
    with ThreadPoolExecutor(a.workers) as pool:
        futures = {
            pool.submit(
                evaluate, a.root, binary, k, plan[k], a.audit, a.limit, a.end
            ): k
            for k in sorted(plan, reverse=True)
        }
        for f in as_completed(futures):
            results[futures[f]] = f.result()
    record(a.root / "results.json", results, a.audit)
    print(
        len(results),
        "complete",
        sum(len(v["accepted"]) == 3 for v in results.values()),
        "mismatches",
        sum(len(v["mismatch"]) for v in results.values()),
    )


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("root", type=Path)
    a.add_argument("sizes")
    a.add_argument("--binary", type=Path)
    a.add_argument("--pin")
    a.add_argument("--workers", type=int, default=2)
    a.add_argument("--limit", type=int, default=180)
    a.add_argument("--end", type=int)
    a.add_argument("--freeze", action="store_true")
    a.add_argument("--audit", action="store_true")
    main(a.parse_args())
