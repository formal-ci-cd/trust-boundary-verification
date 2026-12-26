"""Preregister a matched, larger-size comparison of the two Rust variable orders."""

import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path[:0] = [str(V / "v513"), str(V / "v506")]
from cli513 import (
    check_layout,
    encode,
    layout_failed,
    observe,
    read,
    require,
    run_process,
    sample,
    sha,
    tools,
)
from panel506 import forecast, signature

LIMIT = 19800


def panel(g):
    require(g in ("pilot", "rest"), g)
    return {
        f"{k}-{shape}": (k, shape)
        for k, shape in product([2] if g == "pilot" else [7, 8], ["split", "bypass"])
    }


def registration():
    return {
        "tools": tools(),
        "seconds": LIMIT,
        "plan": sha((D / "plan.md").read_bytes()),
        "expected": {
            name: [signature(sample(k, shape)), forecast(k, shape)]
            for g in ("pilot", "rest")
            for name, (k, shape) in panel(g).items()
        },
    }


def invoke(d, tag, cmd, audit, limit=None):
    p = d / (tag + ".json")
    log = d / (tag + ".log")
    if not audit:
        with p.open("xb") as f:
            f.write(encode([cmd, run_process(cmd, d, log, limit=limit)]))
    args, r = read(p.read_bytes())
    require(cmd == args and r["log"] == sha(log.read_bytes()), (d, tag))
    return r


def prepare(root, b, name, k, shape, audit):
    d = root / name
    if not audit:
        d.mkdir()

    def bind(n, s):
        if not audit:
            (d / n).write_bytes(s)
        require((d / n).read_bytes() == s, n)

    y = sample(k, shape)
    for n, s in y.items():
        bind(n, s)
    obs = invoke(
        d,
        "compile",
        [
            str(b),
            "compile",
            "source.yml",
            "reader.yml",
            "--scenario",
            "settings.json",
            "--no-job-limit",
            "--compare-initial-outcomes",
            "--exact-receipt-outcomes",
            "--output",
            "pair.smv",
        ],
        audit,
    )
    require(not obs["exit"], name)
    smv = (d / "pair.smv").read_bytes()
    m = read((d / "pair.smv.map.json").read_bytes())
    probe, props = observe(m, k, shape, smv)
    mapping = encode(
        {**m, "properties": props, "primary_property": "no_pr_artifact_boundary"}
    )
    bind("probe.smv", probe)
    bind("probe.smv.map.json", mapping)
    return {
        "inputs": signature(y),
        "raw": sha(smv),
        "model": sha(probe),
        "mapping": sha(mapping),
        "build_ms": obs["elapsed_ms"],
    }, props


def one(d, b, order, meta, props, audit, limit=LIMIT):
    cmd = [
        str(b),
        "verify",
        "probe.smv",
        f"--{order}-order",
        "--monolithic",
        "--large-bdd-tables",
        "--answers-only",
        "--timeout",
        str(limit),
        "--log",
        order + ".txt",
    ]
    r = invoke(d, order, cmd, audit, limit + 120)
    log = (d / (order + ".txt")).read_bytes()
    text = (d / (order + ".log")).read_bytes()
    require(
        sha((d / "probe.smv").read_bytes()) == meta["model"]
        and sha((d / "probe.smv.map.json").read_bytes()) == meta["mapping"],
        "fixed",
    )
    if layout_failed(r, log, text, order == "dependency", "layout"):
        return r
    doc = read(text)
    require(
        doc["status"] == "completed-with-unknown-coverage"
        and doc["initial_states_nonempty"]
        is doc["ctl_initial_states_nonempty"]
        is doc["answers_only"]
        is True
        and not doc["witnesses"]
        and b"No deadlock state exists" in log
        and log.count(b"TBV_BDD_CHECKS_FINISHED") == 1,
        "status",
    )
    table = {v["expression"]: v["value"] for v in doc["properties"]}
    require(
        len(props) == len(table) == len(doc["properties"])
        and all(type(x) is bool for x in table.values()),
        "coverage",
    )
    r["positive"] = {k: not table[q] for k, q in props.items()}
    return r


def check(g, doc):
    reg = registration()
    require(
        doc["rows"].keys() == panel(g).keys()
        and doc["tools"] == tools()
        and read((D / "expected.json").read_bytes()) == reg,
        "plan",
    )
    totals = Counter()
    for k, r in doc["rows"].items():
        sig, expected = reg["expected"][k]
        require(sig == r["inputs"], k)
        if all("layout" in r[n] for n in ("job", "dependency")):
            require(r["job"]["layout"] != r["dependency"]["layout"], k)
        for arm in ("job", "dependency"):
            x = r[arm]
            require(
                x["rss_bytes"] > 0
                and x["elapsed_ms"] > 0
                and len(bytes.fromhex(x["solver"])) == 32,
                k,
            )
            check_layout(x, "layout")
            if "unknown" in x:
                require("positive" not in x and (x["exit"] or x["timeout"]), k)
                totals[x["unknown"]] += 1
                continue
            require(x["positive"] == expected and not x["timeout"] and not x["exit"], k)
            totals.update(complete=1, answers=len(expected))
        if all("positive" in r[n] for n in ("job", "dependency")):
            totals["pairs"] += 1
    print(g, totals, flush=True)
    return totals


def run(work, b, g, audit):
    resource.setrlimit(resource.RLIMIT_AS, (6 << 30, 6 << 30))

    def pins():
        return [sha(x.read_bytes()) for x in (b, Path(shutil.which("NuSMV")))]

    require(
        pins() == tools()
        and registration() == read((D / "expected.json").read_bytes()),
        "registration",
    )
    if g == "rest":
        require(
            check("pilot", read((work / "pilot/results.json").read_bytes()))["pairs"]
            == 2,
            "pilot",
        )
    root = work / g
    if not audit:
        root.mkdir()
    inputs = {
        name: prepare(root, b, name, *args, audit) for name, args in panel(g).items()
    }
    rows = {k: r.copy() for k, (r, _) in inputs.items()}
    with ThreadPoolExecutor(8) as pool:
        tasks = {
            pool.submit(one, root / k, b, arm, *pair, audit): (k, arm)
            for k, pair in inputs.items()
            for arm in ("job", "dependency")
        }
        for t in as_completed(tasks):
            k, arm = tasks[t]
            r = rows[k][arm] = t.result()
            print(
                k,
                arm,
                r.get("unknown", "ok"),
                r["elapsed_ms"],
                r["rss_bytes"],
                flush=True,
            )
    doc = {"rows": rows, "tools": pins()}
    path = root / "results.json"
    if not audit:
        with path.open("xb") as f:
            f.write(encode(doc))
    require(read(path.read_bytes()) == doc, "audit")
    check(g, doc)


if __name__ == "__main__":
    if sys.argv[1:] == ["--register"]:
        with (D / "expected.json").open("xb") as f:
            f.write(encode(registration()))
    elif len(sys.argv) == 1:
        for g in ("pilot", "rest"):
            check(g, read((D / f"{g}.json").read_bytes()))
        failed = read((D / "failed-logs.json").read_bytes())
        rows = read((D / "rest.json").read_bytes())["rows"]
        require(
            failed.keys()
            == {n for n, r in rows.items() if r["job"].get("unknown") == "exit"},
            "exit records",
        )
        for name, text in failed.items():
            require(
                sha(text.encode()) == rows[name]["job"]["solver"]
                and "### Out of memory allocating 32736 bytes" in text,
                name,
            )
    else:
        root, b, g, *a = sys.argv[1:]
        require(a in ([], ["--audit"]), "flags")
        run(Path(root), Path(b).resolve(), g, bool(a))
