"""Distinguish removal of a privilege gain from removal of a particular receipt."""

import gzip
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v519"))
from recover519 import (
    encode,
    group,
    inputs,
    load,
    read,
    registered,
    require,
    sha,
    signature,
    tools,
)
from threshold516 import check_layout, invoke, one

PINS = [(V / "v520/compiler.sha256").read_text().strip(), tools()[1]]
MODES = ("base", "read", "skip")
TARGET = "no_pr_artifact_boundary"


def sample(e, f, mode):
    y = inputs(e, f)
    if mode != "base":
        old, new = {
            "read": (b"contents: write", b"contents: read"),
            "skip": (
                b"if: github.event.workflow_run.conclusion == 'failure'",
                b"if: false",
            ),
        }[mode]
        require(y["reader.yml"].count(old) == 1, mode)
        y["reader.yml"] = y["reader.yml"].replace(old, new)
    return y


def forecast(e, f, mode):
    a = not f or 0 not in e
    return {
        TARGET: mode == "base",
        "no_pr_object_restored": True,
        "no_pr_object_available": True,
        "no_success_receipt": True,
        "no_failure_receipt": mode != "skip",
        "no_a_gain": a and mode == "base",
        "no_a_plain": a and mode == "read",
    }


def cohort(g):
    return {
        n + "-" + mode: (e, f, mode) for n, (e, f) in group(g).items() for mode in MODES
    }


def register():
    return {
        "tools": PINS,
        "plan": sha((D / "plan.md").read_bytes()),
        "rows": {
            n: [signature(sample(*args)), forecast(*args)]
            for g in ("pilot", "rest")
            for n, args in cohort(g).items()
        },
    }


def props(m):
    keys = [TARGET, "no_pr_object_restored", "no_pr_object_available"]
    q = {n: m["properties"][n] for n in keys}
    require(m["ir"]["jobs"][0]["id"] == "a" and len(m["object_receipts"]) == 18, "jobs")
    for j, role in [(9, "success"), (10, "failure")]:
        r = [t for t in m["object_receipts"] if t["job"] == j]
        require(
            m["ir"]["jobs"][j]["id"] == f"receive{j - 9}"
            and {x["object"] for x in r} == {f"object_{i}" for i in range(9)},
            role,
        )
        names = [x["received"] + "_pr_restored" for x in r]
        expr = names[0]
        for var in names[1:]:
            expr = f"({expr} | {var})"
        q[f"no_{role}_receipt"] = "AG !" + expr
    q.update(
        no_a_gain="AG !delivery_object_0_gain", no_a_plain="AG !delivery_object_0_plain"
    )
    return q


def run_one(d, b, args, audit):
    if not audit:
        d.mkdir()

    def bind(n, x):
        if not audit:
            (d / n).write_bytes(x)
        require((d / n).read_bytes() == x, n)

    y = sample(*args)
    for n, x in y.items():
        bind(n, x)
    c = invoke(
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
    require(not c["exit"], d)
    m = read((d / "pair.smv.map.json").read_bytes())
    diagnostics = [v["code"] for v in m["ir"]["diagnostics"]]
    require(diagnostics == ["cache-inventory-closed"], diagnostics)
    q = props(m)
    raw = (d / "pair.smv").read_bytes()
    core = b"".join(
        s for s in raw.splitlines(keepends=True) if not s.startswith(b"CTLSPEC NAME ")
    )
    require(b"CTLSPEC" not in core, d)
    model = core + "".join(f"CTLSPEC NAME {n} := {x};\n" for n, x in q.items()).encode()
    mp = encode({**m, "properties": q, "primary_property": TARGET})
    bind("probe.smv", model)
    bind("probe.smv.map.json", mp)
    meta = {
        "inputs": signature(y),
        "model": sha(model),
        "mapping": sha(mp),
        "raw": sha(raw),
        "build_ms": c["elapsed_ms"],
    }
    return {**meta, **one(d, b, "dependency", meta, q, audit, limit=90)}


def check(g, doc):
    reg = load(D / "expected.json.gz")
    require(
        reg == register()
        and doc["tools"] == PINS
        and doc["rows"].keys() == cohort(g).keys(),
        g,
    )
    old = load(V / "v521" / ("ten.json.gz" if g == "pilot" else "large.json.gz"))[
        "rows"
    ]
    c = Counter()
    for name, r in doc["rows"].items():
        digest, want = reg["rows"][name]
        n, mode = name.rsplit("-", 1)
        require(
            digest == r["inputs"]
            and r["build_ms"] > 0
            and r["elapsed_ms"] > 0
            and r["rss_bytes"] > 0
            and all(
                len(bytes.fromhex(r[x])) == 32
                for x in ("raw", "model", "mapping", "solver", "log")
            ),
            name,
        )
        if mode == "base":
            require(
                old[n]["raw"] == r["raw"]
                and old[n]["inputs"] == digest == registered()[n][-2],
                name,
            )
        check_layout(r, "layout")
        if "unknown" in r:
            require("positive" not in r and (r["exit"] or r["timeout"]), name)
            c["unknown"] += 1
            continue
        a = r["positive"]
        require(
            a.keys() == want.keys()
            and not r["exit"]
            and not r["timeout"]
            and all(type(x) is bool for x in a.values()),
            name,
        )
        c.update(
            complete=1,
            answers=len(a),
            different=sum(x != want[k] for k, x in a.items()),
        )
        for key, x in a.items():
            if x:
                c[mode + "_" + key] += 1
    print(g, c, flush=True)
    require(not c["different"], g)
    return c


def run(root, b, g, audit):
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
    require(
        PINS == [sha(x.read_bytes()) for x in (b, Path(shutil.which("NuSMV")))]
        and register() == load(D / "expected.json.gz"),
        "inputs",
    )
    if g == "rest":
        require(
            check("pilot", load(root / "pilot/results.json.gz"))["complete"] == 30,
            "pilot",
        )
    d = root / g
    if not audit:
        d.mkdir()
    rows = {}
    with ThreadPoolExecutor(15) as pool:
        jobs = {
            pool.submit(run_one, d / n, b, args, audit): n
            for n, args in cohort(g).items()
        }
        for future in as_completed(jobs):
            rows[jobs[future]] = future.result()
            if len(rows) % 400 == 0:
                print(g, len(rows), flush=True)
    doc = {"tools": PINS, "rows": rows}
    path = d / "results.json.gz"
    if not audit:
        with path.open("xb") as f:
            f.write(gzip.compress(encode(doc), mtime=0))
    require(load(path) == doc, "audit")
    check(g, doc)


if __name__ == "__main__":
    if sys.argv[1:] == ["--register"]:
        with (D / "expected.json.gz").open("xb") as f:
            f.write(gzip.compress(encode(register()), mtime=0))
    elif len(sys.argv) == 1:
        for g in ("pilot", "rest"):
            check(g, load(D / (g + ".json.gz")))
    else:
        root, b, g, *flags = sys.argv[1:]
        require(flags in ([], ["--audit"]), "flags")
        run(Path(root), Path(b).resolve(), g, bool(flags))
