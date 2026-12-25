"""Paired end-to-end measurements on a fixed synthetic entry-state question."""

import resource
import shutil
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v276"))
from run276 import (
    dump,
    frozen,
    inputs,
    order,
    parse,
    read,
    require,
    run,
    run_process,
    sha,
)

NAME = "no_denied_outcome_saved_entry_only_no"
CAP = 43200
MODES = ("grouped", "single")
PIN = "c5ddc784ce86f194455cbff967782ff327faaca5f8d0b566f4096195a8615f5c"


def files(n, chain, kind):
    y = inputs(n, chain, kind)
    cfg = read(y["settings.json"])
    cfg["classify_completions"] = True
    y["settings.json"] = frozen(cfg)
    return y


def registry():
    reg = {}
    for n in (10, 22, 31, 40, 48):
        for chain in (False, True):
            for kind in ("K", "R"):
                args = (n, chain, kind)
                f = files(*args)
                key = f"{n}-" + ("chain" if chain else "wide") + "-" + kind
                reg[key] = {
                    "args": args,
                    "expected": kind == "K",
                    "hashes": {k: sha(v) for k, v in f.items()},
                }
    return reg


def prepare(path, b, row, audit):
    if not audit:
        path.mkdir()
        for n, y in files(*row["args"]).items():
            (path / n).write_bytes(y)
    require(
        all(sha((path / n).read_bytes()) == h for n, h in row["hashes"].items()),
        "input",
    )
    cmd = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--no-job-limit",
        "--output",
        "pair.smv",
    ]
    if not audit:
        dump(path / "build.json", run(cmd, path, "compile"))
    c = read((path / "build.json").read_bytes())
    require(c["cmd"] == cmd and c["code"] == 0, "build")
    model = (path / "pair.smv").read_bytes()
    mapping = (path / "pair.smv.map.json").read_bytes()
    m = read(mapping)
    q = m["run_pair"]["denied_artifact_route"]
    [obj] = [x for x in m["objects"] if x["id"] == q["object"]]
    [rc] = [x for x in m["object_receipts"] if x["received"] == q["received"]]
    require(
        (obj["job"], obj["step"], rc["job"], rc["step"], rc["object"])
        == (0, 6, row["args"][0], 0, obj["id"]),
        "binding",
    )
    require(
        len(m["ir"]["jobs"]) == row["args"][0] + 1
        and len(m["object_receipts"]) == 4
        and m["disable_cancel_input"]
        and m["require_artifact_selection"]
        and [x["code"] for x in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "scope",
    )
    core, sep, tail = model.partition(b"CTLSPEC NAME ")
    require(
        sep and all(line.startswith(sep) for line in (sep + tail).splitlines()), "body"
    )
    expr = m["properties"][NAME]
    require(model.count(f"CTLSPEC NAME {NAME} := {expr};\n".encode()) == 1, "query")
    probe = core + f"CTLSPEC FALSE;\nCTLSPEC {expr};\n".encode()
    p = path / "probe.smv"
    if not audit:
        p.write_bytes(probe)
    require(p.read_bytes() == probe, "probe")
    options = order(path, m, audit, False)
    return {
        "model": sha(model),
        "map": sha(mapping),
        "build_ms": c["ms"],
        "vars": len(m["variables"]),
        "probe": sha(probe),
        "expr": expr,
        "options": options,
        "order": sha((path / "byjob.ord").read_bytes()),
    }


def read_decision(raw, log, exit_code):
    # このCLIは標準出力へJSON，標準エラーへ理由を出す．記録は2ストリームの連結．
    suffix = "エラー: timeout\n".encode()
    if not raw.endswith(suffix):
        return read(raw)
    body = raw.removesuffix(suffix)
    marker = b"--- CTL decision ---\n"
    if exit_code != 1 or log.count(marker) != 1 or log.partition(marker)[2] != body:
        raise ValueError("unconfirmed CLI timeout")
    decision = read(body)
    if (
        not isinstance(decision, dict)
        or decision.get("status") != "timeout"
        or "formula_value" not in decision
        or decision["formula_value"] is not None
    ):
        raise ValueError("invalid timeout result")
    return decision


def solve(path, info, mode, b, audit, cap):
    direct = mode == "grouped"
    cmd = (
        ["NuSMV", "-ctt", "-dcx", *info["options"], "probe.smv"]
        if direct
        else [
            str(b),
            "verify",
            "pair.smv",
            "--ctl-decision",
            NAME,
            "--ctl-forward",
            "--ctl-static-domain",
            "--timeout",
            str(cap),
            "--log",
            "single-ctl.log",
        ]
    )
    log = path / (mode + ".log")
    out = path / (mode + ".json")
    if not audit:
        # CLI has its own timeout and waits for both subprocesses.
        obs = run_process(cmd, path, log, limit=cap if direct else None)
        if not direct and (path / "single-ctl.log").exists():
            obs["solver_log"] = sha((path / "single-ctl.log").read_bytes())
        dump(out, {"cmd": cmd, **obs})
    r = read(out.read_bytes())
    raw = log.read_bytes()
    require(r["cmd"] == cmd and r["log"] == sha(raw), "log")
    if r["timeout"]:
        return {**r, "unknown": "timeout"}
    if direct:
        if r["exit"]:
            return {**r, "unknown": "execution"}
        try:
            answers, _ = parse(raw.decode(), {"properties": {NAME: info["expr"]}})
            return {**r, "reachable": answers[NAME]}
        except (KeyError, ValueError):
            return {**r, "unknown": "response"}
    if "solver_log" not in r:
        return {**r, "unknown": "no-log"}
    require(
        sha((path / "single-ctl.log").read_bytes()) == r["solver_log"], "two phase log"
    )
    try:
        d = read_decision(raw, (path / "single-ctl.log").read_bytes(), r["exit"])
    except ValueError:
        return {**r, "unknown": "response"}
    require(
        d["model_sha256"] == info["model"]
        and d["map_sha256"] == info["map"]
        and d["expression"] == info["expr"]
        and d["property"] == NAME
        and d["ctl_forward"]
        and d["ctl_static_domain"],
        "single",
    )
    r.update(domain=d["domain_seconds"], query=d["query_seconds"])
    if r["exit"] or not d["status"].startswith("completed-"):
        return {**r, "unknown": d["status"]}
    require(
        d["total"]
        and d["initial_states_nonempty"]
        and d["ctl_initial_states_nonempty"]
        and type(d["formula_value"]) is bool,
        "preconditions",
    )
    return {**r, "reachable": not d["formula_value"]}


def worker_limits():
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    # Keep the inherited stack limit for the solver. Only shrink Python threads.
    threading.stack_size(2 << 20)


def check_slots():
    worker_limits()
    count = 2 * len(registry())
    gate = threading.Barrier(count, timeout=15)

    def worker():
        gate.wait()
        return (threading.get_ident(), resource.getrlimit(resource.RLIMIT_STACK))

    with ThreadPoolExecutor(count) as pool:
        futures = [pool.submit(worker) for _ in range(count)]
        rows = [f.result() for f in futures]
    require(
        len({ident for ident, _ in rows}) == count
        and {stack for _, stack in rows} == {resource.getrlimit(resource.RLIMIT_STACK)},
        "worker capacity",
    )
    print(
        "workers",
        count,
        "stack limit",
        rows[0][1],
        "thread stack",
        threading.stack_size(),
    )


def trial(d, b, pilot, audit):
    worker_limits()
    reg = registry()
    require(sha(frozen(reg)) == PIN, "registry")
    if pilot:
        reg = {k: v for k, v in reg.items() if k.startswith("10-")}

    def stamp():
        return [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))]

    tools = stamp()
    if not audit:
        d.mkdir()
    rows = {k: prepare(d / k, b, r, audit) for k, r in reg.items()}
    cap = 900 if pilot else CAP
    with ThreadPoolExecutor(2 * len(rows)) as pool:
        jobs = {
            pool.submit(solve, d / k, r, m, b, audit, cap): (k, m)
            for k, r in rows.items()
            for m in MODES
        }
        for j in as_completed(jobs):
            k, m = jobs[j]
            result = j.result()
            rows[k][m] = result
            print(
                k,
                m,
                result["elapsed_ms"],
                result["rss_bytes"],
                result.get("reachable", result.get("unknown")),
                flush=True,
            )
    require(tools == stamp(), "executables")
    out = {"tools": tools, "rows": rows, "cap": cap, "pin": PIN}
    if not audit:
        dump(d / "results.json", out)
    require(read((d / "results.json").read_bytes()) == out, "replay")
    bad = [
        (k, m)
        for k, v in rows.items()
        for m in MODES
        if v[m].get("reachable") != reg[k]["expected"]
        and ("unknown" not in v[m] or pilot)
    ]
    require(not bad, bad)


if __name__ == "__main__":
    if sys.argv[1:] == ["--check-workers"]:
        check_slots()
    elif len(sys.argv) == 1:
        print(sha(frozen(registry())))
    else:
        trial(
            Path(sys.argv[1]).resolve(),
            Path(sys.argv[2]).resolve(),
            "--pilot" in sys.argv,
            "--audit" in sys.argv,
        )
