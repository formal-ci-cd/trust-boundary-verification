"""Run the full checker, retain every incomplete execution and compare the primary answer."""

from pathlib import Path
import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor
import resource
import sys
import shutil
from collections import Counter

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v59"))
from distance import MEM, read, write, require, sha, named

LIMIT = 1500


def trial(a, k):
    row = a.first["records"][k]
    src = a.models / "steps" / k
    model = src / "model.smv"
    mapping = src / "model.smv.map.json"
    require(
        sha(model) == row["model"] and sha(mapping) == row["mapping"], "byte identity"
    )
    fields = read(mapping)["properties"]
    d = a.out / k
    args = [
        "verify",
        str(model.resolve()),
        "--dynamic-reordering",
        "--log",
        "solver.log",
        "--timeout",
        str(LIMIT),
    ]
    if not a.audit:
        d.mkdir()
        raw = named.run_process([a.binary, *args], d, d / "stdout", None, None)
        write(
            d / "execution.json",
            dict(args=args, proc=raw, solver_log=sha(d / "solver.log")),
        )
    meta = read(d / "execution.json")
    require(
        meta["args"] == args
        and sha(d / "stdout") == meta["proc"]["log"]
        and sha(d / "solver.log") == meta["solver_log"],
        "logs",
    )
    text = (d / "solver.log").read_text(errors="replace")
    require(text.startswith("command: NuSMV -dynamic -ctt "), "method")
    report = text.rsplit("--- verification summary ---\n", 1)
    summary = json.loads(report[1]) if len(report) == 2 else {}
    status = summary.get("status", "invalid")
    raw = meta["proc"]
    observed = len(
        re.findall(
            r"^-- specification (?!FALSE\s+is ).+ is (?:true|false)$", report[0], re.M
        )
    )
    total = "No deadlock state exists" in report[0]
    got = "unknown"
    if status.startswith("completed-"):
        require(
            not raw["exit"]
            and not summary["exit_code"]
            and read(d / "stdout") == summary
            and total
            and summary["initial_states_nonempty"] is True
            and summary["ctl_initial_states_nonempty"] is True,
            "complete",
        )
        pairs = [(p["expression"], p["value"]) for p in summary["properties"]]
        require(
            observed == len(fields)
            and sorted(s for s, _ in pairs) == sorted(fields.values())
            and all(type(v) is bool for _, v in pairs),
            "answers",
        )
        [v] = [v for e, v in pairs if e == "AG !l2_target"]
        got = "unreachable" if v else "reachable"
    ref = a.retry["rows"].get(k + "/bdd", row["bdd"])
    require(ref["answer"] == row["expected"], "baseline")
    if not a.audit:
        print(k, status, got, raw["elapsed_ms"], flush=True)
    return k, dict(
        expected=ref["answer"],
        got=got,
        observed_totality=total,
        planned=len(fields),
        observed=observed,
        status=status,
        solver_log=meta["solver_log"],
        **{k: raw[k] for k in ("rss_bytes", "elapsed_ms", "cpu_ms", "exit")},
    )


def main(a):
    resource.setrlimit(resource.RLIMIT_AS, (MEM, MEM))
    a.first = read(V / "v60/xeon-first.json")
    a.retry = read(V / "v60/xeon-hour.json")
    require(
        a.retry["prior"] == sha(V / "v60/xeon-first.json")
        and sha(a.binary) == read(a.models / "summary.json")["binary"]
        and a.first["solver"] == sha(Path(shutil.which("NuSMV"))),
        "identity",
    )
    if not a.audit:
        a.out.mkdir()
    keys = sorted(
        k for k, r in a.first["records"].items() if not a.pilot or r["n"] == 0
    )
    with ThreadPoolExecutor(8) as pool:
        rows = dict(pool.map(lambda k: trial(a, k), keys))
    total = dict(
        binary=sha(a.binary),
        solver=a.first["solver"],
        limit=LIMIT,
        source=a.retry["prior"],
        rows=rows,
        counts=Counter(r["status"] for r in rows.values()),
        mismatches=[
            k for k, r in rows.items() if r["got"] not in ("unknown", r["expected"])
        ],
        answers=Counter(r["got"] for r in rows.values()),
        ctl=sum(r["planned"] for r in rows.values() if r["got"] != "unknown"),
    )
    p = a.out / "summary.json"
    if not a.audit:
        write(p, total)
    require(read(p) == total, "audit")
    print(total["counts"], total["answers"], total["mismatches"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "models", "out"):
        p.add_argument(k, type=Path)
    p.add_argument("--audit", action="store_true")
    p.add_argument("--pilot", action="store_true")
    main(p.parse_args())
