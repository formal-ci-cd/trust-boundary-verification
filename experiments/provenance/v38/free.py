"""Measure the original unconstrained choice relation on synthetic inventory fixtures."""

import argparse
import shutil
import sys
import time
from collections import Counter
from pathlib import Path
from statistics import median

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v37"))
from factors import (
    TERMS,
    assess,
    constant,
    digest,
    named,
    read,
    recipes,
    require,
    window,
    write,
)

METHODS = ["sat", "backward"]
GROUPS = ["free", "fixed"]
PHASES = ["first", "second"]
RETRY_LIMIT = 16200


def prepare(a, key, pin):
    src = a.source / key
    for name, value in pin.items():
        require(digest(src / name) == value, name)
    orig = (src / "base.smv").read_text().split("\nCTLSPEC ")[0]
    fixed = (src / "model.smv").read_text()
    suffix = fixed.removeprefix(orig + "\n").splitlines()
    n = int(key.rsplit("-", 1)[1]) + 3
    require(
        fixed.startswith(orig + "\n")
        and len(suffix) == n * 2
        and all(x.startswith("TRANS ") for x in suffix),
        "projection",
    )
    constant.bindings(fixed, n)
    q = read(src / "sat/record.json")["terms"]
    terms = {t: q[t] for t in TERMS}
    expected = (src / "sat/q.smv").read_text()
    require(
        expected
        == fixed
        + "\nDEFINE\n"
        + "".join(f"  v16_{k} := {v};\n" for k, v in terms.items()),
        "terms",
    )
    paths = {}
    for group, code in [("fixed", fixed), ("free", orig)]:
        path = a.out / "sources" / key / group / "model.smv"
        if not a.audit:
            path.parent.mkdir(parents=True)
            path.write_text(code)
        require(path.read_text() == code, "model")
        paths[group] = path
    return paths, terms


def run(a, phase, k, group, method):
    path = a.out / phase / k / group / method
    models, q = a.prepared[k]
    base = models[group]
    limit = 720 if phase == "retry" else 60
    if not a.audit:
        path.mkdir(parents=True)
        info = named.check(path, base, q, method, 16, limit)
        write(path / "row.json", info)
    info = read(path / "row.json")
    require(
        info["terms"] == q
        and digest(path / "commands") == a.pins[k][method + "/commands"],
        "recipe",
    )
    recipes.parse(
        (path / "commands").read_text(), TERMS, 16 if method == "sat" else 0, False
    )
    if group == "fixed":
        require(digest(path / "q.smv") == a.pins[k]["sat/q.smv"], "pinned")
    elif phase != "first":
        for name in ["q.smv", "commands"]:
            require(
                digest(path / name)
                == digest(a.out / "first" / k / group / method / name),
                "retry drift",
            )
    ans = assess.verify_direct(path, base, q, True)
    expected = {
        "initial": "reach",
        "both": "reach",
        "single": "reach" if k.startswith("per-") else "unreachable",
    }
    if info["timeout"]:
        require(
            info["elapsed_ms"] >= limit * 1000 - 20
            and set(ans.values()) == {"unknown"},
            "timeout",
        )
    status = (
        "timeout"
        if info["timeout"]
        else "error"
        if info["exit"]
        else "unknown"
        if "unknown" in ans.values()
        else "match"
        if expected == ans
        else "different"
    )
    row = {
        n: info[n]
        for n in [
            "elapsed_ms",
            "cpu_ms",
            "rss_bytes",
            "exit",
            "log",
            "model",
            "answers",
        ]
    }
    row.update(stage=window(path), status=status)
    print(
        phase,
        k,
        group,
        method,
        row["status"],
        row["stage"],
        row["elapsed_ms"],
        flush=True,
    )
    return row


def totals(items):
    return (
        {
            "statuses": Counter(v["status"] for v in items),
            "median_budget_ms": median(v["elapsed_ms"] for v in items),
            "max_rss_bytes": max(v["rss_bytes"] for v in items),
        }
        if items
        else {}
    )


def main(a):
    if not a.audit:
        a.out.mkdir()
    a.pins = read(V / "v34/model-pins.json")
    keys = sorted(a.pins, key=lambda k: (int(k.rsplit("-", 1)[1]), k))
    require(len(keys) == 24, "models")
    a.prepared = {k: prepare(a, k, a.pins[k]) for k in keys}
    records = {}
    for j, phase in enumerate(PHASES):
        for i, k in enumerate(keys):
            for group in GROUPS if (i + j) % 2 == 0 else reversed(GROUPS):
                for method in METHODS:
                    records[f"{phase}/{k}/{group}/{method}"] = run(
                        a, phase, k, group, method
                    )
    targets = [
        (k, m)
        for k in keys
        for m in METHODS
        if records[f"first/{k}/free/{m}"]["status"] == "timeout"
    ]
    start = time.monotonic()
    skipped = []
    for k, m in targets:
        if (not a.audit and time.monotonic() - start > RETRY_LIMIT - 720) or (
            a.audit and not (a.out / "retry" / k / "free" / m).exists()
        ):
            skipped.append([k, m])
            continue
        require(not skipped, "not a prefix")
        records[f"retry/{k}/free/{m}"] = run(a, "retry", k, "free", m)
    counts = {}
    for phase in [*PHASES, "retry"]:
        for g in GROUPS:
            for m in METHODS:
                items = [
                    r
                    for p, r in records.items()
                    if p.startswith(phase + "/") and p.endswith("/" + g + "/" + m)
                ]
                if phase != "retry":
                    require(len(items) == 24, "group size")
                if items:
                    counts[f"{phase}/{g}/{m}"] = totals(items)
    result = {
        "solver": digest(Path(shutil.which("NuSMV"))),
        "targets": [list(x) for x in targets],
        "skipped": skipped,
        "counts": counts,
        "records": records,
    }
    if not a.audit:
        write(a.out / "results.json", result)
    require(read(a.out / "results.json") == result, "audit")
    print("verified", len(records), len(targets), len(skipped))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("source", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
