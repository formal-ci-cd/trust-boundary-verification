"""Trace the primary predicate on the unchanged 56-72-job models. Validate SAT inputs independently."""

import re
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from tempfile import TemporaryDirectory

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / n) for n in ("v477", "v410", "v427")]
import run477 as parent
from replay427 import dump, normalize, read, replay, require, run_process, sha
from select410 import receipt

TOOLS = parent.full.PINS
PROP = "no_pr_artifact_boundary"


def prior():
    return {
        k: r
        for g in ("pilot", "rest")
        for k, r in read((D.parent / f"v478/{g}.json").read_bytes())["rows"].items()
    }


def case(d, archive, b, k, y, audit):
    if not audit:
        d.mkdir()
    require(all((archive / n).read_bytes() == v for n, v in y.items()), (k, "input"))
    raw = (archive / "pair.smv").read_bytes()
    meta = (archive / "pair.smv.map.json").read_bytes()
    m = read(meta)
    old = prior()[k]["source"]
    filtered = b"".join(
        s
        for s in raw.splitlines(keepends=True)
        if not s.startswith((b"  delivery_", b"CTLSPEC NAME no_delivery_"))
    )
    require(sha(filtered) == old["model"], k)
    for n, data in [("pair.smv", raw), ("pair.smv.map.json", meta)]:
        if not audit:
            (d / n).write_bytes(data)
        require((d / n).read_bytes() == data, "copy")
    args = [
        str(b),
        "verify",
        "pair.smv",
        "--job-order",
        "--monolithic",
        "--ag-only",
        "--property",
        PROP,
        "--timeout",
        "43200",
        "--log",
        "solver.log",
    ]
    log = d / "call.log"
    if not audit:
        dump(d / "call.json", {"cmd": args, **run_process(args, d, log, limit=43320)})
    rec = read((d / "call.json").read_bytes())
    require(
        rec.pop("cmd") == args and rec["log"] == sha(log.read_bytes()), "invocation"
    )
    solver = (d / "solver.log").read_bytes()
    rec.update(
        model=sha(raw),
        mapping=sha(meta),
        solver_log=sha(solver),
        prior=sha(filtered),
        deadlock_checked=b"No deadlock state exists" in solver,
    )
    if rec["exit"] or rec["timeout"]:
        rec["unknown"] = (
            "timeout"
            if rec["timeout"] or b'"status": "timeout"' in log.read_bytes()
            else "exit"
        )
        return rec
    [fingerprint] = re.findall(rb"(?m)^job_order_sha256: ([a-f0-9]{64})$", solver)
    rec["order"] = fingerprint.decode()
    data = read(log.read_bytes())
    expr = m["properties"][PROP]
    require(
        data["status"] == "completed-with-unknown-coverage"
        and data["initial_states_nonempty"]
        is data["ctl_initial_states_nonempty"]
        is data["ag_inputs_replayed"]
        is True
        and data["selected_properties"] == {PROP: expr}
        and data["properties"] == [{"expression": expr, "value": False}],
        "verification",
    )
    [w] = data["witnesses"]
    require(
        w["property"] == expr
        and w["states"][-1]["values"]["pr_artifact_boundary"] == "TRUE",
        "target",
    )
    xs, us, _ = normalize(w["states"], m)
    rec["steps"] = len(us)
    rec["route"] = receipt(m, w["states"], True, "sample")
    with TemporaryDirectory(dir=d) as tmp:
        folder = Path(tmp)
        (folder / "pair.smv").write_bytes(raw)
        seed, cert, *_ = replay(folder, xs, us, False)
    rec["xml"] = seed
    rec["replay"] = cert
    return rec


def check(g, doc):
    baseline = prior()
    require(
        doc["inputs"] == parent.registration()
        and doc["tools"] == TOOLS
        and doc["rows"].keys() == parent.keys(g).keys(),
        "coverage",
    )
    totals = Counter()
    for k, r in doc["rows"].items():
        ref = baseline[k]
        require(
            r["prior"] == ref["source"]["model"]
            and r["elapsed_ms"] > 0
            and r["rss_bytes"] > 0
            and all(
                len(bytes.fromhex(r[n])) == 32
                for n in ("model", "mapping", "solver_log", "log")
            ),
            "source",
        )
        if "unknown" in r:
            require((r["exit"] or r["timeout"]) and "route" not in r, "unconfirmed")
            totals[r["unknown"]] += 1
            continue
        obj, start, i, receiver, role, save, take = r["route"]
        require(
            r["deadlock_checked"]
            and not r["exit"]
            and not r["timeout"]
            and r["order"] == ref["order"]
            and obj == f"object_{i - 4}"
            and start == 0
            and receiver == int(k.split("-")[0])
            and role == "write"
            and 0 < save < take <= r["steps"]
            and len(bytes.fromhex(r["xml"])) == len(bytes.fromhex(r["replay"])) == 32,
            (k, "path"),
        )
        totals.update(verified=1, steps=r["steps"])
    print(g, totals, flush=True)
    return totals


def main(work, archive, b, g, audit):
    resource.setrlimit(resource.RLIMIT_AS, (8 << 30, 8 << 30))

    def tools():
        return [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))]

    require(tools() == TOOLS and g in ("pilot", "rest"), "tools")
    if g == "rest":
        require(
            check("pilot", read((work / "pilot/results.json").read_bytes()))["verified"]
            == 2,
            "pilot",
        )
    d = work / g
    if not audit:
        d.mkdir()
    rows = {}
    with ThreadPoolExecutor(10) as pool:
        jobs = {
            pool.submit(case, d / k, archive / g / "exact" / k, b, k, y, audit): k
            for k, y in parent.keys(g).items()
        }
        for t in as_completed(jobs):
            k = jobs[t]
            r = rows[k] = t.result()
            if not audit:
                dump(d / k / "evidence.json", r)
            require(r == read((d / k / "evidence.json").read_bytes()), "repeat")
            print(k, r["elapsed_ms"], r.get("unknown", r.get("route")), flush=True)
    doc = {"inputs": parent.registration(), "tools": tools(), "rows": rows}
    if not audit:
        dump(d / "results.json", doc)
    require(doc == read((d / "results.json").read_bytes()), "record")
    check(g, doc)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for g in ("pilot", "rest"):
            check(g, read((D / f"{g}.json").read_bytes()))
    else:
        work, archive, b, g, *opts = sys.argv[1:]
        require(opts in ([], ["--audit"]), "flags")
        main(Path(work), Path(archive), Path(b).resolve(), g, bool(opts))
