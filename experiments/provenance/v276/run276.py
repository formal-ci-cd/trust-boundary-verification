"""Compare two complete BDD runs without changing the generated transition system."""

import resource
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from panel276 import PROP, V, design, frozen, inputs, require, sha

sys.path.insert(0, str(V / "v263"))
from order263 import dump, order, read, run_process
from solve261 import parse, run

PIN = "48ba80113263d45b0537123bd2c378a3e4f1d0343788af7dc8d30bace2cf2777"
CAP = 43200


def prepare(path, b, r, audit):
    y = inputs(*r["args"])
    cmd = [
        str(b),
        "compile",
        "source.yml",
        "reader.yml",
        "--scenario",
        "settings.json",
        "--output",
        "pair.smv",
    ]
    if not audit:
        path.mkdir()
        for n, data in y.items():
            (path / n).write_bytes(data)
        dump(path / "compile.json", run(cmd, path, "compile"))
    c = read((path / "compile.json").read_bytes())
    require(
        c["cmd"] == cmd
        and c["code"] == 0
        and all(sha((path / n).read_bytes()) == r["hashes"][n] for n in y),
        "input",
    )
    model = (path / "pair.smv").read_bytes()
    m = read((path / "pair.smv.map.json").read_bytes())
    q = m["run_pair"]["denied_artifact_route"]
    [obj] = [o for o in m["objects"] if o["id"] == q["object"]]
    [rc] = [o for o in m["object_receipts"] if o["received"] == q["received"]]
    require(
        (obj["job"], obj["step"], rc["job"], rc["step"], rc["object"])
        == (0, 6, r["args"][0], 0, obj["id"]),
        "binding",
    )
    require(
        q["rule"] == read(y["settings.json"])["denied_artifact_route"]
        and m["disable_cancel_input"]
        and m["require_artifact_selection"],
        "policy",
    )
    require(
        len(m["object_receipts"]) == 4
        and len(m["ir"]["jobs"]) == 1 + r["args"][0]
        and [x["code"] for x in m["ir"]["diagnostics"]] == ["cache-inventory-closed"],
        "premises",
    )
    head, sep, tail = model.partition(b"CTLSPEC NAME ")
    require(
        sep and all(s.startswith(sep) for s in (sep + tail).splitlines()), "queries"
    )
    props = {k: m["properties"]["no_" + v] for k, v in PROP.items()}
    props["same_initial"] = (
        "!(EF (denied_outcome_saved & EF denied_outcome_yes) & EF (denied_outcome_saved & EF denied_outcome_no))"
    )
    probe = (
        head
        + b"CTLSPEC FALSE;\n"
        + "".join(f"CTLSPEC {v};\n" for v in props.values()).encode()
    )
    if not audit:
        (path / "probe.smv").write_bytes(probe)
    require((path / "probe.smv").read_bytes() == probe, "probe")
    options = order(path, m, audit, False)
    info = {
        "model": sha(model),
        "probe": sha(probe),
        "order": sha((path / "byjob.ord").read_bytes()),
        "variables": len(m["variables"]),
        "compile_ms": c["ms"],
    }
    return info, props, options


def solve(path, mode, flags, props, deadline, audit):
    args = ["NuSMV", "-ctt", "-dcx", *flags, "probe.smv"]
    log = path / (mode + ".log")
    file = path / (mode + ".json")
    if not audit:
        limit = max(0, min(CAP, int(deadline - time.time() - 60)))
        info = {"args": args, "limit": limit}
        if limit:
            info.update(run_process(args, path, log, limit=limit))
        dump(file, info)
    r = read(file.read_bytes())
    require(r["args"] == args and 0 <= r["limit"] <= CAP, "args")
    if not r["limit"]:
        require(not log.exists() and set(r) == {"args", "limit"}, "queue")
        return {**r, "unknown": "not-started"}
    require(r["log"] == sha(log.read_bytes()), "raw log")
    if r["timeout"] or r["exit"]:
        return {**r, "unknown": "timeout" if r["timeout"] else "execution"}
    try:
        values, _ = parse(log.read_text(errors="replace"), {"properties": props})
        return {**r, "answers": [values[t] for t in props]}
    except (ValueError, KeyError) as e:
        return {**r, "unknown": str(e)}


def main(d, b, deadline, audit, pilot):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))
    ref = design()
    require(sha(frozen(ref)) == PIN, "registry")
    if pilot:
        ref = {k: v for k, v in ref.items() if v["args"][0] <= 4}

    def tools():
        return {
            "solver": sha(Path(shutil.which("NuSMV")).read_bytes()),
            "binary": sha(b.read_bytes()),
        }

    meta = tools()
    if not audit:
        d.mkdir()
    rows = {}
    todo = {}
    for k, r in sorted(ref.items(), reverse=True):
        info, props, flags = prepare(d / k, b, r, audit)
        rows[k] = info
        for mode, opts in [("dynamic", ["-dynamic"]), ("grouped", flags)]:
            todo[k, mode] = (opts, props)
    with ThreadPoolExecutor(28) as executor:
        jobs = {
            executor.submit(solve, d / k, t, flags, props, deadline, audit): (k, t)
            for (k, t), (flags, props) in todo.items()
        }
        for job in as_completed(jobs):
            k, t = jobs[job]
            r = rows[k][t] = job.result()
            if not audit:
                print(k, t, r.get("unknown", "ok"), r.get("elapsed_ms"), flush=True)
    require(meta == tools(), "tools")
    result = {"meta": meta, "pin": PIN, "rows": rows}
    if not audit:
        dump(d / "results.json", result)
    require(read((d / "results.json").read_bytes()) == result, "record")
    unknown = [(k, t) for k, t in todo if "unknown" in rows[k][t]]
    delta = [
        (k, t)
        for k, t in todo
        if (k, t) not in unknown and rows[k][t]["answers"] != ref[k]["expected"]
    ]
    print(len(todo), "unknown", unknown, "different", delta, flush=True)
    if pilot:
        require(not delta and not unknown, "pilot")


if __name__ == "__main__":
    main(
        Path(sys.argv[1]),
        Path(sys.argv[2]).resolve(),
        int(sys.argv[3]),
        "--audit" in sys.argv,
        "--pilot" in sys.argv,
    )
