"""Cross-check the dependency-ordered Rust driver against the direct solver's bit order."""

import re
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v511"))
from dependency511 import (
    TOOLS,
    cases,
    encode,
    observe,
    read,
    registration,
    require,
    run_process,
    sample,
    sha,
)


def tools():
    return [(D / "compiler.sha256").read_text().strip(), TOOLS[1]]


def stage(g):
    return {
        f"{k}-{mode}": (k, mode)
        for k, mode, arm in cases(g).values()
        if arm == "adjacent"
    }


def layout_failed(row, solver, output, dependency, field):
    """An interrupted order readback supplies neither an observed order nor any answer."""
    digests = re.findall(rb"(?m)^job_order_sha256: ([a-f0-9]{64})$", solver)
    row["solver"] = sha(solver)
    failed = bool(row["exit"] or row["timeout"])
    if failed:
        row["unknown"] = (
            "timeout" if row["timeout"] or b'"status": "timeout"' in output else "exit"
        )
        if not digests:
            row["stage"] = "order-unconfirmed"
            return True
    require(
        len(digests) == 1
        and solver.count(b"job_order_mode: dependency") == int(dependency),
        "order readback",
    )
    row[field] = digests[0].decode()
    return failed


def check_layout(row, field):
    if row.get("stage") == "order-unconfirmed":
        require(
            field not in row
            and "positive" not in row
            and row.get("unknown") in ("timeout", "exit")
            and (row["timeout"] or row["exit"]),
            field,
        )
    else:
        require("stage" not in row and len(bytes.fromhex(row[field])) == 32, field)


def one(d, src, alt, name, k, mode, b, audit):
    parent = src / name
    if not audit:
        d.mkdir()
    require(
        all((parent / n).read_bytes() == v for n, v in sample(k, mode).items()), name
    )
    m = read((parent / "pair.smv.map.json").read_bytes())
    model, props = observe(m, k, mode, (parent / "pair.smv").read_bytes())
    mapping = (parent / "probe.smv.map.json").read_bytes()
    require(
        (parent / "probe.smv").read_bytes() == model
        and read(mapping)["properties"] == props,
        name,
    )
    previously = alt / (name + "-adjacent")
    order = (previously / "input.ord").read_bytes()
    require(order == (previously / "actual.ord").read_bytes(), "readback")
    for n, content in (("probe.smv", model), ("probe.smv.map.json", mapping)):
        if not audit:
            (d / n).write_bytes(content)
        require((d / n).read_bytes() == content, "copy")
    args = [
        str(b),
        "verify",
        "probe.smv",
        "--dependency-order",
        "--monolithic",
        "--large-bdd-tables",
        "--answers-only",
        "--timeout",
        "3600",
        "--log",
        "solver.log",
    ]
    path = d / "time.json"
    log = d / "call.log"
    if not audit:
        with path.open("xb") as out:
            out.write(encode([args, run_process(args, d, log, limit=3700)]))
    cmd, r = read(path.read_bytes())
    require(cmd == args and sha(log.read_bytes()) == r["log"], name)
    text = (d / "solver.log").read_bytes()
    r.update(model=sha(model), mapping=sha(mapping))
    failed = layout_failed(r, text, log.read_bytes(), True, "order")
    if "order" in r:
        require(r["order"] == sha(order), name)
    if failed:
        return r
    doc = read(log.read_bytes())
    require(
        b"No deadlock state exists" in text
        and text.count(b"TBV_BDD_CHECKS_FINISHED") == 1
        and doc["initial_states_nonempty"]
        is doc["ctl_initial_states_nonempty"]
        is doc["answers_only"]
        is True
        and not doc["witnesses"]
        and doc["status"] == "completed-with-unknown-coverage",
        name,
    )
    values = {a["expression"]: a["value"] for a in doc["properties"]}
    require(
        len(values) == len(doc["properties"]) == len(props)
        and all(type(v) is bool for v in values.values()),
        name,
    )
    r["positive"] = {n: not values[q] for n, q in props.items()}
    return r


def check(g, doc):
    ref = registration()
    require(
        ref == read((V / "v506/expected.json").read_bytes())
        and doc["tools"] == tools()
        and doc["rows"].keys() == stage(g).keys(),
        g,
    )
    totals = Counter()
    for name, r in doc["rows"].items():
        require(
            all(
                len(bytes.fromhex(r[n])) == 32
                for n in ("model", "mapping", "log", "solver")
            ),
            name,
        )
        check_layout(r, "order")
        if "unknown" in r:
            require("positive" not in r and (r["exit"] or r["timeout"]), name)
            totals[r["unknown"]] += 1
        else:
            require(
                r["positive"] == ref["rows"][name][1]
                and not r["timeout"]
                and not r["exit"],
                name,
            )
            totals.update(complete=1, checked=len(r["positive"]))
    print(g, totals, flush=True)
    return totals


def main(work, src, alt, b, g, audit):
    resource.setrlimit(resource.RLIMIT_AS, (5 << 30, 5 << 30))

    def pins():
        return [sha(p.read_bytes()) for p in (b, Path(shutil.which("NuSMV")))]

    require(pins() == tools(), "tools")
    if g == "rest":
        require(
            check("pilot", read((work / "pilot/results.json").read_bytes()))["complete"]
            == 2,
            "pilot",
        )
    root = work / g
    if not audit:
        root.mkdir()
    rows = {}
    with ThreadPoolExecutor(8) as pool:
        jobs = {
            pool.submit(one, root / name, src / g, alt / g, name, *args, b, audit): name
            for name, args in stage(g).items()
        }
        for j in as_completed(jobs):
            key = jobs[j]
            r = rows[key] = j.result()
            print(key, r.get("unknown", "ok"), r["elapsed_ms"], flush=True)
    doc = {"tools": pins(), "rows": rows}
    if not audit:
        with (root / "results.json").open("xb") as out:
            out.write(encode(doc))
    require(read((root / "results.json").read_bytes()) == doc, g)
    check(g, doc)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        for g in ("pilot", "rest"):
            check(g, read((D / (g + ".json")).read_bytes()))
    else:
        work, src, alt, b, g, *flags = sys.argv[1:]
        require(flags in ([], ["--audit"]), "flags")
        main(Path(work), Path(src), Path(alt), Path(b).resolve(), g, bool(flags))
