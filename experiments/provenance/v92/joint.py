"""Exercise the external PR history on the three frozen synthetic families."""

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter
import json, sys, argparse, time

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / f"v{i}") for i in [79, 88, 89]]
from experiment import (
    build,
    read,
    emit,
    require,
    digest,
    generate,
    fixture,
    check_solver,
    sha,
    canonical,
)
from cli import verify, named
import sibling, upstream

SYMBOLS = {"any": "pr_placement", "contents-write": "pr_placement_contents_write"}


def entries():
    for k, r in generate().items():
        x = r["expected"]
        yield k, fixture(r["options"]), [], (x["place"], x["source_fork"], x["scope"])
    for k, r in upstream.design():
        x = r["expected"]
        yield (
            k,
            upstream.files(r["options"]),
            ["--require-artifact-selection"],
            (x["placed"], x["fork_placement"], x["scoped"]),
        )
    for k, r in sibling.design():
        x = r["expected"]
        extra = [
            "--observe-member",
            "object_0:sample.txt",
            "--require-artifact-selection",
            "--trace-lineage",
            "object_0:sample.txt",
            "--lineage-receipt",
            "1:0",
        ]
        if r["x"]["assume"]:
            extra += ["--assume-upload-input"]
        yield (
            k,
            sibling.files(r["x"], r["mode"]),
            extra,
            (x["sibling"], x["target_fork"], x["target_writable"]),
        )


def packed(files, extra, expected):
    return dict(
        files={n: sha(v) for n, v in files.items()},
        opts=extra,
        answers=["reach" if t else "unreachable" for t in expected],
    )


def safety(b, m, d, kind, sym, limit, audit, depth=32):
    cmd = [
        b,
        "verify",
        m.resolve(),
        "--timeout",
        str(limit),
        "--log",
        "verify.log",
        "--safety-only",
        kind,
    ]
    if kind == "sat":
        cmd += ["--sat-bound", str(depth)]
    raw = d / "answer.json"
    log = d / "verify.log"
    if not audit:
        d.mkdir()
        r = named.run_process(cmd, d, raw, None, limit + 25)
        emit(
            d / "record.json",
            dict(
                args=list(map(str, cmd)),
                smv=digest(m),
                mapping=digest(m.with_suffix(".smv.map.json")),
                verify=digest(log) if log.exists() else None,
                **r,
            ),
        )
    r = read(d / "record.json")
    require(
        r["args"] == list(map(str, cmd))
        and r["log"] == digest(raw)
        and r["smv"] == digest(m)
        and r["mapping"] == digest(m.with_suffix(".smv.map.json"))
        and r["verify"] == (digest(log) if log.exists() else None),
        "audit",
    )
    row = dict(
        answer="unknown",
        reason="timeout" if r["timeout"] else "aborted",
        ms=r["elapsed_ms"],
        log=r["verify"],
        rss=r["rss_bytes"],
    )
    try:
        v, stop = json.JSONDecoder().raw_decode(raw.read_text().lstrip())
    except ValueError:
        return row
    row["reason"] = v.get("status", row["reason"])
    if r["timeout"] or r["exit"] or v.get("exit_code") != 0:
        return row
    require(
        raw.read_text().lstrip()[stop:].strip() == ""
        and v["initial_states_nonempty"] is True
        and v["status"] == "completed-safety-only",
        "complete",
    )
    require(
        v["mode"] == kind
        and v["property"] == "no_" + sym
        and v["expression"] == "AG !" + sym
        and v["totality_checked"] is False,
        "property",
    )
    text = log.read_text().split("--- safety-only commands ---")[0]
    require(
        all(text.count("TBV_WINDOW_" + x) == 1 for x in ["INITIAL", "TARGET", "DONE"]),
        "markers",
    )
    row["answer"] = {"reachable": "reach", "unreachable": "unreachable"}[
        v["reachability"]
    ]
    return row


def ctl_values(b, m, d, audit):
    agg = verify(b, m, d, "ctl", 160, audit)
    if agg["answer"] == "unknown":
        return ["unknown"] * 3
    data = read(d / "answer.json")

    def lookup(sym):
        [x] = [
            r["value"] for r in data["properties"] if r["expression"] == "AG !" + sym
        ]
        require(type(x) is bool, "verdict")
        return "unreachable" if x else "reach"

    return [agg["answer"]] + [lookup(sym) for sym in SYMBOLS.values()]


def check(b, d, inputs, audit, methods):
    files, extra, expected = inputs
    target = packed(*inputs)["answers"]
    rows = {}
    for i, (mode, sym) in enumerate(SYMBOLS.items(), 1):
        root = d / mode
        doc = build(b, root, files, audit, [*extra, "--trace-pr-placement", mode])
        require(
            isinstance(doc, dict)
            and doc["primary_property"] == "no_" + sym
            and doc["properties"]["no_" + sym] == "AG !" + sym,
            "primary",
        )
        require(all("pr_placed" in p for p in doc["run_pair"]["placements"]), "history")
        m = root / "pair.smv"
        if i == 1:
            rows.update(model=digest(m), ctl=ctl_values(b, m, d / "ctl", audit))
        require(digest(m) == rows["model"], "same smv")
        rows[mode] = {j: safety(b, m, root / j, j, sym, 120, audit) for j in methods}
    rows["expected"] = target
    rows["match"] = rows["ctl"] == target and all(
        rows[mode][j]["answer"] == target[i]
        for i, mode in enumerate(SYMBOLS, 1)
        for j in methods
    )
    return rows


def run(a):
    b = a.binary.resolve()
    check_solver()
    inputs = {k: (f, e, x) for k, f, e, x in entries()}
    plan = {k: packed(*r) for k, r in inputs.items()}
    d = a.root
    require(len(plan) == 3744, "cases")
    if a.freeze:
        emit(d / "plan.json", plan)
        print(digest(d / "plan.json"), digest(b))
        return
    require(
        digest(d / "plan.json") == a.pin
        and read(d / "plan.json") == plan
        and digest(b) == a.build,
        "pins",
    )
    base = d / ("pilot" if a.small else "grid")
    if not a.audit:
        base.mkdir()
    keys = list(plan)
    if a.small:
        subset = {}
        for k in keys:
            subset.setdefault((k[0], tuple(plan[k]["answers"])), k)
        keys = list(subset.values())
    rows = {}
    with ThreadPoolExecutor(a.workers) as pool:
        tasks = {
            pool.submit(check, b, base / k, inputs[k], a.audit, ["sat", "bdd"]): k
            for k in keys
        }
        for i, f in enumerate(as_completed(tasks), 1):
            rows[tasks[f]] = f.result()
            if i % 128 == 0:
                print(
                    time.strftime("%X"),
                    i,
                    Counter(r["match"] for r in rows.values()),
                    flush=True,
                )
    emit(base / "rows.json", rows)
    print(len(rows), Counter(r["match"] for r in rows.values()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for n in ("binary", "root"):
        p.add_argument(n, type=Path)
    for n in ("freeze", "small", "audit"):
        p.add_argument("--" + n, action="store_true")
    p.add_argument("--pin")
    p.add_argument("--build")
    p.add_argument("--workers", type=int, default=12)
    run(p.parse_args())
