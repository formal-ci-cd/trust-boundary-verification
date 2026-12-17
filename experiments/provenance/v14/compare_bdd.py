"""Check the four BDD configurations against the completed, unsliced evidence table."""

import json
import re
import sys
from collections import Counter
from pathlib import Path

import alternative
from records import distribution
from resolve import check, data, read, sha

MODES = ("bdd", "sift", "backward", "backward-sift")


def run(d, source):
    expected = read(source / "internal.json")
    actual = {(x["group"], x["kind"], x["id"]): x for x in expected}
    check(
        len(actual) == len(expected)
        and all(r["result"] in ("absent", "present") for r in expected),
        "incomplete decisions",
    )
    absent = {k for k, r in actual.items() if r["result"] == "absent"}
    standard = alternative.REQUEST
    all_cases = {}
    digests = {}
    for label in MODES:
        folder = d / label
        command = alternative.SIFT if "sift" in label else standard
        if "backward" in label:
            command = command.replace(
                b'check_invar -p "!v3_received"', b'check_invar -s backward -p "!v3_received"'
            )
        alternative.REQUEST = command
        alternative.run(source, folder, "finish")
        records = read(folder / "answers.json")
        check(len(records) == 10 and len({r["model"] for r in records}) == 10, "sample")
        check(
            {(r["group"], r["kind"], r["id"]) for r in records if r["expected"] == "absent"}
            == absent,
            "negative census",
        )
        ids = list(map(int, (folder / "order").read_text().splitlines()))
        digests[label] = {
            "inputs": sha(folder / "SHA256SUMS"),
            "archive": sha(folder / "traces.tgz"),
        }
        for i, raw, meta in data(folder, ids):
            row = records[i]
            check(row["raw"] == meta["raw"], "log")
            key = (row["group"], row["kind"], row["id"])
            check(
                actual[key]["model"] == row["model"] and actual[key]["result"] == row["expected"],
                "not identical",
            )
            check(row["observed"] in ("unknown", row["expected"]), "contradiction")
            t = raw.decode(errors="replace")
            memory = bool(
                re.search(
                    r"lack of memory|out of memory|memory exhausted|malloc failed", t, re.IGNORECASE
                )
            )
            reason = (
                "ok"
                if row["observed"] != "unknown"
                else "timeout"
                if row["exit"] == 124
                else "memory"
                if memory
                else "other"
            )
            check(not memory or reason != "ok", "ignored warning")
            all_cases.setdefault(key, {})[label] = dict(
                status=row["observed"], memory_diagnostic=memory, reason=reason, **meta
            )
    combined = Counter()
    metrics = {}
    for label in MODES:
        vals = [m[label] for m in all_cases.values()]
        ms = [v["elapsed_ms"] for v in vals if v["status"] != "unknown"]
        metrics[label] = {
            "exit": Counter(v["exit"] for v in vals),
            "reasons": Counter(v["reason"] for v in vals),
            "memory_diagnostics": sum(v["memory_diagnostic"] for v in vals),
            "completed_ms": distribution(ms),
            "within_seconds": {
                str(t): sum(v <= 1000 * t for v in ms) for t in (60, 600, 3600, 8100)
            },
            "max_hwm_kib": max(v["sampled_hwm_kib"] or 0 for v in vals),
        }
    for k, m in all_cases.items():
        check(set(m) == set(MODES), "unpaired")
        pattern = "".join("1" if m[v]["status"] != "unknown" else "0" for v in MODES)
        combined[actual[k]["result"] + "-" + pattern] += 1
    report = {"order": MODES, "patterns": combined, "metrics": metrics, "pins": digests}
    report["at_least_one_answer"] = Counter(
        actual[k]["result"]
        for k, m in all_cases.items()
        if any(x["status"] != "unknown" for x in m.values())
    )
    report["either_sift_direction"] = Counter(
        actual[k]["result"]
        for k, m in all_cases.items()
        if any(m[l]["status"] != "unknown" for l in ["sift", "backward-sift"])
    )
    (d / "bdd-comparison.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(combined)
    for k, v in metrics.items():
        print(k, v["reasons"], v["memory_diagnostics"])


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
