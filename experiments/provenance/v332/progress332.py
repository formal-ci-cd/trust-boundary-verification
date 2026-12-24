"""Read accepted answers only. Unfinished records stay pending and have no duration or polarity."""

import math
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v316"), str(V / "v330")]
from recover316 import (
    CAP,
    EXTRA,
    MODES,
    PIN,
    dump,
    frozen,
    prepare,
    read,
    registry,
    require,
    sha,
    solve,
)
from sweep330 import bench
from test328 import assess, select


def brief(s):
    require(
        s["elapsed_ms"] > 0 and s["rss_bytes"] > 0 and len(s["log"]) == 64, "metrics"
    )
    return {k: v for k, v in s.items() if k not in ("args", "cmd")}


def answer_one(src, k, rec, mode, b, declared=None):
    w = src / k
    if not (w / (mode + ".json")).exists():
        return {"pending": True, "started": (w / (mode + ".log")).is_file()}
    obs = solve(w, rec, mode, b, True, CAP)
    if declared is not None:
        require(declared == obs, "direct trial")
    return brief(obs)


def answer_many(src, sweep, k, b, row, reduced):
    group = "compact" if reduced else "pilot" if k.startswith("10-") else "full"
    w = sweep / group / k
    if not (w / "row.json").is_file():
        return {"pending": True, "started": (w / "solver.log").is_file()}
    rec = bench(src, sweep / group, b, k, row, group, True)
    return {
        "projection_ms": rec["projection_ms"],
        "order_check_ms": rec["order_check_ms"],
        "probe": rec["probe"],
        **brief(rec["result"]),
    }


def status(r):
    if r.get("pending"):
        return "pending" if r["started"] else "not_started"
    if "unknown" in r:
        return r["unknown"]
    return "answered"


ALL_MODES = (*MODES, "compact", "full")
FIELDS = {"model", "map", "probe", "order", "options", "expr", "vars", "build_ms"}
EXPR = "AG !(!denied_outcome_saved & EX ((denied_outcome_saved & EF denied_outcome_no) & !(EF denied_outcome_yes)))"
UNKNOWN = {
    "grouped": {"timeout", "execution", "response"},
    "single": {
        "timeout",
        "no-log",
        "response",
        "verification-failed",
        "empty-initial-domain",
        "non-total-model",
        "empty-ctl-initial-domain",
    },
    "compact": {"timeout", "exit"},
    "full": {"timeout", "exit"},
}


def nonnegative(x):
    return type(x) in (int, float) and math.isfinite(x) and x >= 0


def hash_ok(x):
    return isinstance(x, str) and re.fullmatch("[0-9a-f]{64}", x)


def validate(r, mode, want, expected, complete):
    if "pending" in r:
        require(
            not complete
            and set(r) == {"pending", "started"}
            and r["pending"] is True
            and type(r["started"]) is bool,
            "pending",
        )
        return status(r)
    fields = {"elapsed_ms", "rss_bytes", "cpu_ms", "log", "exit", "timeout"}
    require(
        fields <= r.keys()
        and nonnegative(r["elapsed_ms"])
        and r["elapsed_ms"] > 0
        and nonnegative(r["cpu_ms"])
        and type(r["rss_bytes"]) is int
        and r["rss_bytes"] > 0
        and hash_ok(r["log"])
        and type(r["exit"]) is int
        and type(r["timeout"]) is bool,
        "metrics",
    )
    if mode not in MODES:
        fields.update(("projection_ms", "order_check_ms", "probe"))
        require(
            hash_ok(r["probe"])
            and all(nonnegative(r[k]) for k in ("projection_ms", "order_check_ms")),
            "preparation",
        )
    if mode == "single" and "solver_log" in r:
        fields.add("solver_log")
        require(hash_ok(r["solver_log"]), "solver log")
        if "domain" in r:
            fields.update(("domain", "query"))
            require(
                nonnegative(r["domain"])
                and (r["query"] is None or nonnegative(r["query"]))
                and 1000 * (r["domain"] + (r["query"] or 0)) <= r["elapsed_ms"] + 1,
                "single phases",
            )
    if "unknown" in r:
        require(
            r["unknown"] in UNKNOWN[mode] and set(r) == fields | {"unknown"},
            "unknown fields",
        )
        require(not r["timeout"] or r["unknown"] == "timeout", "timeout")
        if mode != "single" and not r["timeout"]:
            reason = "execution" if mode == "grouped" else "exit"
            require(
                r["unknown"] == (reason if r["exit"] else "response"), "failure stage"
            )
        if mode == "single":
            require((r["unknown"] == "no-log") == ("solver_log" not in r), "single log")
            require(
                (r["unknown"] in {"no-log", "response"}) == ("domain" not in r),
                "single phases",
            )
    else:
        require(r["exit"] == 0 and not r["timeout"], "failed answer")
        if mode in MODES:
            require(
                set(r) == fields | {"reachable"} and r["reachable"] is expected,
                "one answer",
            )
            if mode == "single":
                require(
                    "solver_log" in r and nonnegative(r.get("query")),
                    "missing single phases",
                )
        else:
            require(
                set(r) == fields | {"answers", "errors", "model"}
                and r["model"] == r["probe"]
                and r["errors"] == []
                and r["answers"] == want
                and len(want) == 29
                and all(type(x) is int for x in r["answers"].values()),
                "29 answers",
            )
    return status(r)


def recount(out, complete=False, direct=False, emit=True):
    rep = registry()
    keys = {"pin", "tools", "cap", "rows"}
    if direct:
        keys.add("origin")
        require(out.get("origin") == "direct-40", "not a direct rerun")
    require(set(out) - {"counts"} == keys, "unexpected snapshot fields")
    require(out["pin"] == PIN == sha(frozen(rep)) and out["cap"] == CAP, "pin")
    base = read((V / "v328/large.json").read_bytes())
    audit = read((V / "v329/checks.json").read_bytes())
    require(
        base["tools"] == out["tools"] and rep.keys() == out["rows"].keys(), "inventory"
    )
    assess(base, True)
    counters = Counter()
    for k, row in out["rows"].items():
        require(set(row) == FIELDS | set(ALL_MODES) | {"supplement"}, "row fields")
        require(
            [row["model"], row["map"]] == audit["pairs"][k]
            and row["probe"] == base["rows"][k]["source"]
            and row["expr"] == EXPR
            and row["options"] == ["-i", "byjob.ord"]
            and hash_ok(row["order"]),
            k,
        )
        require(
            row["supplement"]
            == ([] if direct else [v for v in MODES if (k, v) in EXTRA]),
            "source",
        )
        require(
            type(row["vars"]) is int
            and row["vars"] > 0
            and nonnegative(row["build_ms"])
            and row["build_ms"] > 0,
            k,
        )
        want = select(rep[k]["args"][-1])
        want.update(
            no_denied_artifact_available=True,
            no_denied_artifact_restored_contents_write=True,
        )
        for m in ALL_MODES:
            result = validate(
                row[m], m, want, rep[k]["expected"], complete or (direct and m in MODES)
            )
            counters[m + "/" + result] += 1
    if emit:
        print(dict(counters))
    return dict(counters)


def verify(out, complete=False, direct=False):
    require(
        out["counts"] == recount(out, complete, direct, False)
        and all(type(x) is int for x in out["counts"].values()),
        "totals",
    )


def main(src, extra, sweep, b, output):
    stamp = [sha(b.read_bytes()), sha(Path(shutil.which("NuSMV")).read_bytes())]
    direct = extra is None
    rep = registry()
    if direct:
        fresh = read((src / "results.json").read_bytes())
        require(
            fresh == {"pin": PIN, "tools": stamp, "cap": CAP, "rows": fresh["rows"]}
            and fresh["rows"].keys() == rep.keys(),
            "direct registry",
        )
    else:
        missing = {
            (k, m) for k in rep for m in MODES if not (src / k / (m + ".log")).is_file()
        }
        require(
            missing == EXTRA
            and all(not (src / k / (m + ".json")).exists() for k, m in EXTRA)
            and not any(
                (extra / k / (m + ext)).exists()
                for k in rep
                for m in MODES
                if (k, m) not in EXTRA
                for ext in (".log", ".json")
            ),
            "original 29 and supplement 11",
        )
    rows = {}
    for k, row in rep.items():
        info = prepare(src / k, b, row, True)
        declared = fresh["rows"][k] if direct else None
        if direct:
            require(
                set(declared) == FIELDS | set(MODES)
                and all(isinstance(declared[m], dict) for m in MODES)
                and all(declared[f] == info[f] for f in FIELDS),
                "direct setup",
            )
        elif any((k, m) in EXTRA for m in MODES):
            other = prepare(extra / k, b, row, True)
            require(info == {**other, "build_ms": info["build_ms"]}, "identical input")
        info["supplement"] = [] if direct else [m for m in MODES if (k, m) in EXTRA]
        for m in MODES:
            info[m] = answer_one(
                extra if m in info["supplement"] else src,
                k,
                info,
                m,
                b,
                declared[m] if direct else None,
            )
        for m in ("compact", "full"):
            info[m] = answer_many(src, sweep, k, b, row, m == "compact")
        rows[k] = info
    out = {"tools": stamp, "pin": PIN, "cap": CAP, "rows": rows}
    if direct:
        out["origin"] = "direct-40"
    out["counts"] = recount(out, direct=direct)
    dump(output, out)


if __name__ == "__main__":
    import argparse

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--direct",
        action="store_true",
        help="use one fresh 40-trial run rather than the original 29 + 11",
    )
    cli.add_argument(
        "--complete",
        action="store_true",
        help="reject pending and unstarted rows when verifying a snapshot",
    )
    cli.add_argument(
        "paths",
        type=Path,
        nargs="+",
        help="snapshot, or SRC [EXTRA] SWEEP BINARY OUTPUT",
    )
    args = cli.parse_args()
    paths = [p.resolve() for p in args.paths]
    if len(paths) == 1:
        obj = read(paths[0].read_bytes())
        verify(obj, args.complete, args.direct)
        print(obj["counts"])
    elif not args.complete and len(paths) == (4 if args.direct else 5):
        if args.direct:
            paths.insert(1, None)
        main(*paths)
    else:
        cli.error("expected snapshot or SRC [EXTRA] SWEEP BINARY OUTPUT")
