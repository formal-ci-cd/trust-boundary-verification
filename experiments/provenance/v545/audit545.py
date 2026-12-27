"""Audit the fixed v539/v540 packet. With a local directory, bind every result to local NuSMV output."""

import json
import math
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path
from statistics import mean

D = Path(__file__).resolve().parent
V = D.parent
A = V / "v539"
B = V / "v540"
sys.path[:0] = [str(A), str(B)]
from design539 import ensure
from log539 import log_values
from score539 import load


def strict(row):
    ensure(
        row["status"] == "completed-with-unknown-coverage"
        and row["reach"]
        and all(type(x) is bool for x in row["reach"].values()),
        "invalid verdict",
    )


def time_row(t, keys):
    for k in keys:
        ensure(type(t.get(k)) in (float, int) and math.isfinite(t[k]) and t[k] > 0, k)


def rss(calls):
    ensure(len(calls) == 3, "solver count")
    for s in calls:
        time_row(s, ["ms"])
        ensure(
            type(s["exit"]) is int
            and s["exit"] == 0
            and type(s["bytes"]) is int
            and s["bytes"] > 0,
            "solver completion",
        )
    return max(s["bytes"] for s in calls)


def bind(folder, named, files, rec=None, direct=False):
    for filename, h in files.items():
        ensure(sha256((folder / filename).read_bytes()).hexdigest() == h, "digest")
    log = log_values(
        (folder / "solver.log").read_text(),
        (folder / ("response.json" if direct else "verify.out")).read_text(),
    )
    ensure(
        (direct or len(named) == len(log))
        and all(log[k] is (not v) for k, v in named.items()),
        "answer disagreement",
    )
    if rec is not None:
        ensure(
            rec
            == [json.loads(s) for s in (folder / "rss.jsonl").read_text().splitlines()],
            "RSS log",
        )


def packet(w):
    fixed = load(A / "frozen.json")
    measured = load(A / "measure.json")["rows"]
    normal, timed = [load(A / f"{s}.json") for s in ("normal", "timed")]
    ensure(
        len(fixed) == 384
        and fixed.keys() == measured.keys() == normal.keys() == timed.keys(),
        "coverage",
    )
    positive = Counter()
    for k, r in measured.items():
        strict(r)
        time_row(normal[k], ("compile_ms", "verify_ms"))
        time_row(timed[k], ("compile_ms", "verify_ms"))
        rss(timed[k]["solver"])
        ensure(r["reach"] == fixed[k]["expected"] and len(r["reach"]) == 11, k)
        positive.update(n for n, v in r["reach"].items() if v)
        if w:
            files = {"pair.smv": r["smv"], "probe.smv": r["probe"]} | fixed[k]["sha"]
            q = {"AG !obs_" + n: v for n, v in r["reach"].items()}
            bind(w / "one" / k, q, files)
            bind(w / "two" / k, q, files, timed[k]["solver"])
            direct = {
                "AG !pr_object_restored": r["reach"]["external"],
                "AG !pr_artifact_boundary": r["reach"]["boundary"],
            }
            bind(w / "direct" / k, direct, {"pair.smv": r["smv"]}, direct=True)
    ensure(
        [
            positive[x]
            for x in (
                "restored",
                "external",
                "boundary",
                "terminal_tuple",
                "different_tuple",
            )
        ]
        == [48, 24, 12, 384, 0],
        "aggregate",
    )
    ref = load(B / "scale.json")
    reports = {}
    for label, doc in (("alias", ref), ("scale-confirm", load(D / "confirm.json"))):
        ensure(
            all(doc[k] == ref[k] for k in ("compiler", "solver")), "executable identity"
        )
        if w:
            ensure(
                (w / label / "scale.json").read_bytes()
                == (
                    B / "scale.json" if label == "alias" else D / "confirm.json"
                ).read_bytes(),
                "raw copy",
            )
        ensure(
            len(doc["rows"]) == 18 and doc["rows"].keys() == ref["rows"].keys(),
            "scale cohort",
        )
        reports[label] = {}
        for k, rows in doc["rows"].items():
            ensure(len(rows) == 3, "repeats")
            for i, r in enumerate(rows):
                strict(r)
                time_row(r, ("compile_ms", "ms"))
                ensure(
                    all(
                        r[f] == ref["rows"][k][0][f]
                        for f in ("model", "probe", "reach", "variables", "inputs")
                    ),
                    k,
                )
                ensure(
                    r["reach"]
                    == {
                        "all": True,
                        "missing": False,
                        "boundary": k.endswith("-write"),
                    },
                    k,
                )
                if w:
                    named = {
                        "AG !obs_all": True,
                        "AG !obs_missing": False,
                        "AG !pr_artifact_boundary": k.endswith("-write"),
                    }
                    bind(
                        w / label / f"{k}-{i}",
                        named,
                        r["inputs"] | {"pair.smv": r["model"], "test.smv": r["probe"]},
                        r.get("solver"),
                    )
            peak = rss(rows[2]["solver"])
            if k.startswith("8-") and k.endswith("-write"):
                reports[label][k] = [
                    round(mean(r["ms"] for r in rows[:2]) / 1000, 3),
                    round(peak / 1048576, 2),
                ]
    return reports


if __name__ == "__main__":
    print(packet(Path(sys.argv[1]) if len(sys.argv) > 1 else None))
