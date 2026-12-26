"""Recheck the prior 1/29-query panel, with traces enabled and no state projection."""

import re
import resource
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / t) for t in ("v387", "v316")]
from scale316 import NAME
from solver387 import (
    BASE,
    dump,
    expectation,
    queries,
    read,
    require,
    run_process,
    sha,
    source,
)

TOOLS = [(D.parent / "v422/compiler.sha256").read_text().strip(), source()["tools"][1]]
LEVELS = ("pilot", "medium", "large")


def group(k):
    if k.startswith("10-wide-"):
        return "pilot"
    return "large" if int(k.split("-")[0]) >= 40 else "medium"


def one(d, k, tag, old, models, b, audit, *, answers_only=False):
    if not audit:
        d.mkdir()
    for fname, field in [("pair.smv", "model"), ("pair.smv.map.json", "map")]:
        path = d / fname
        data = (models / k / fname).read_bytes()
        require(sha(data) == old[field], field)
        if not audit:
            path.write_bytes(data)
        require(path.read_bytes() == data, "copy")
    m = read((d / "pair.smv.map.json").read_bytes())
    specs = queries(m)
    for n in (
        "no_denied_artifact_available",
        "no_denied_artifact_restored_contents_write",
    ):
        specs[n] = m["properties"][n]
    core = (d / "pair.smv").read_bytes().split(b"CTLSPEC NAME ", 1)[0]
    if tag == "one":
        specs = {NAME: specs[NAME]}
    probe = (
        core
        + b"CTLSPEC FALSE;\n"
        + b"".join(f"CTLSPEC {q};\n".encode() for q in specs.values())
    )
    require(
        sha(probe) == (old["probe"] if tag == "one" else old["full"]["probe"]),
        "same questions",
    )
    cmd = [
        str(b),
        "verify",
        "pair.smv",
        "--job-order",
        "--monolithic",
        "--large-bdd-tables",
        *(["--answers-only"] if answers_only else []),
        "--timeout",
        "43200",
        "--log",
        "solver.log",
        *[f for n in specs for f in ("--property", n)],
    ]
    log = d / "result.log"
    rec = d / "call.json"
    if not audit:
        dump(rec, {"cmd": cmd, **run_process(cmd, d, log, limit=43320)})
    r = read(rec.read_bytes())
    text = (d / "solver.log").read_bytes()
    require(r.pop("cmd") == cmd and r["log"] == sha(log.read_bytes()), "command")
    r.update(
        model=old["model"], mapping=old["map"], probe=sha(probe), solver_log=sha(text)
    )
    if r["exit"] or r["timeout"]:
        r["unknown"] = (
            "timeout"
            if r["timeout"] or b'"status": "timeout"' in log.read_bytes()
            else "exit"
        )
        return r
    report = read(log.read_bytes())
    require(
        report["status"] == "completed-with-unknown-coverage"
        and report["initial_states_nonempty"] is True
        and report["ctl_initial_states_nonempty"] is True
        and report["selected_properties"] == specs,
        "domain and queries",
    )
    require(
        b"No deadlock state exists" in text
        and (b" -mono -dcx -source " if answers_only else b" -mono -source ") in text
        and text.count(b"TBV_BDD_CHECKS_FINISHED") == 1,
        "confirmation",
    )
    [order] = re.findall(rb"(?m)^job_order_sha256: ([a-f0-9]{64})$", text)
    require(order.decode() == old["order"], "order")
    props = report["properties"]
    a = {p["expression"]: p["value"] for p in props}
    require(
        len(a) == len(props) == len(specs) and all(type(v) is bool for v in a.values()),
        "response",
    )
    if answers_only:
        require(
            report["answers_only"] is True
            and report["witnesses"] == []
            and b"-> State:" not in text
            and b"Trace Type:" not in text,
            "answers only",
        )
        r["answers_only"] = True
    else:
        require(
            "answers_only" not in report
            and Counter(w["property"] for w in report["witnesses"])
            == Counter(e for e, v in a.items() if not v),
            "coverage",
        )
    r["order"] = order.decode()
    r["answers"] = {n: not a[e] for n, e in specs.items()}
    r["lengths"] = {
        n: len(w["states"])
        for n, e in specs.items()
        for w in report["witnesses"]
        if e == w["property"]
    }
    return r


def check(out, phase, *, pins=TOOLS):
    ref = source()["rows"]
    keys = {k + "_" + t for k in ref if group(k) == phase for t in ("one", "all")}
    require(
        out["tools"] == pins and out["source"] == BASE and out["rows"].keys() == keys,
        "coverage",
    )
    total = Counter()
    for label, r in out["rows"].items():
        k, tag = label.split("_")
        row = ref[k]
        require(
            r["model"] == row["model"]
            and r["mapping"] == row["map"]
            and r["probe"] == (row["probe"] if tag == "one" else row["full"]["probe"])
            and r["elapsed_ms"] > 0
            and r["rss_bytes"] > 0,
            "inputs",
        )
        if "unknown" in r:
            require(
                phase != "pilot" and (r["exit"] or r["timeout"]) and "answers" not in r,
                "unknown",
            )
            total[r["unknown"]] += 1
            continue
        want = expectation(k) if tag == "all" else {NAME: row["grouped"]["reachable"]}
        require(
            want[NAME] == row["grouped"]["reachable"]
            and r["answers"] == want
            and all(type(t) is bool for t in r["answers"].values())
            and r["exit"] == 0
            and not r["timeout"]
            and r["order"] == row["order"],
            "answers",
        )
        require(
            set(r["lengths"]) == {n for n, v in want.items() if v}
            and all(size > 0 for size in r["lengths"].values()),
            (k, tag, "paths", r["lengths"]),
        )
        total.update({tag: 1, "answers": len(want), "witnesses": len(r["lengths"])})
    print(phase, dict(total), flush=True)
    return total


def main(root, models, b, phase, audit, *, pins=TOOLS):
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))

    def tools():
        return [sha(t.read_bytes()) for t in (b, Path(shutil.which("NuSMV")))]

    require(tools() == pins, "tools")
    for prev in LEVELS[: LEVELS.index(phase)]:
        check(read((root / prev / "results.json").read_bytes()), prev, pins=pins)
    d = root / phase
    if not audit:
        d.mkdir()
    results = {}
    with ThreadPoolExecutor(6) as pool:
        tasks = {
            pool.submit(one, d / (k + "_" + t), k, t, r, models, b, audit): k + "_" + t
            for k, r in source()["rows"].items()
            if group(k) == phase
            for t in ("one", "all")
        }
        for task in as_completed(tasks):
            name = tasks[task]
            rec = results[name] = task.result()
            print(name, rec.get("unknown", "ok"), rec["elapsed_ms"], flush=True)
    out = {"tools": tools(), "source": BASE, "rows": results}
    if not audit:
        dump(d / "results.json", out)
    require(read((d / "results.json").read_bytes()) == out, "replay")
    check(out, phase, pins=pins)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main(
            Path(sys.argv[1]),
            Path(sys.argv[2]),
            Path(sys.argv[3]).resolve(),
            sys.argv[4],
            "--audit" in sys.argv,
        )
    else:
        print(
            sum(
                (check(read((D / (n + ".json")).read_bytes()), n) for n in LEVELS),
                Counter(),
            )
        )
