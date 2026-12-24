"""Verify the frozen forecast, count read-outs, and digest overlaps."""

import math
import re
import sys
from collections import Counter
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from pathlib import Path

from forecast341 import V, forecast
from measure341 import CMD, LIMIT, PIN, SPACE, extract, plan, read, require

HERE = Path(__file__).resolve().parent


def compare(display, expected):
    if re.fullmatch("[0-9]+", display):
        return "integer" if int(display) == int(expected) else "different"
    require(
        re.fullmatch(r"[1-9](?:\.\d{1,5})?[eE][+-]?\d+", display), "scientific notation"
    )
    with localcontext() as ctx:
        ctx.prec = 64
        target = Decimal(expected)
        unit = Decimal(1).scaleb(target.adjusted() - 5)
        shown = Decimal(display)
        return (
            "rounded"
            if target.quantize(unit, rounding=ROUND_HALF_EVEN) == shown
            else "different"
        )


def validate(x, r):
    fields = {
        "core",
        "probe",
        "order",
        "log",
        "elapsed_ms",
        "cpu_ms",
        "rss_bytes",
        "exit",
        "timeout",
    }
    require(
        fields <= x.keys() and type(x["exit"]) is int and type(x["timeout"]) is bool,
        "trial",
    )
    require(
        all(
            re.fullmatch("[0-9a-f]{64}", x[k])
            for k in ("core", "probe", "order", "log")
        ),
        "digests",
    )
    require(r["order"] in (None, x["order"]), "pinned order")
    require(
        all(
            type(x[k]) in (int, float) and math.isfinite(x[k]) and x[k] >= 0
            for k in ("elapsed_ms", "cpu_ms", "rss_bytes")
        ),
        "metrics",
    )
    if "unknown" in x:
        why = "timeout" if x["timeout"] else "execution" if x["exit"] else "response"
        require(set(x) == fields | {"unknown"} and x["unknown"] == why, "unknown")
        return "unknown"
    require(
        set(x) == fields | {"diameter", "states"}
        and type(x["diameter"]) is int
        and not x["exit"]
        and not x["timeout"],
        "answer",
    )
    return compare(x["states"], r["states"])


def summarize(pool, results):
    f = plan()
    require(
        results
        == {
            "pool": pool,
            "pin": PIN,
            "command": CMD,
            "limit": LIMIT,
            "space": SPACE,
            "rows": results["rows"],
            "solver": f["solver"],
        },
        "fixed methods",
    )
    expected = {k: r for k, r in f["rows"].items() if r["pool"] == pool}
    require(results["rows"].keys() == expected.keys(), "inventory")
    prior = read((V / "v289/summary.json").read_bytes())
    previous = {x["core"] for x in prior.values()}
    counts = {k: Counter() for k in ("total", "overlap", "other-dag", "size")}
    for k, r in expected.items():
        x = results["rows"][k]
        verdict = validate(x, r)
        overlap = x["core"] in previous
        for key in ("total", r["group"]):
            record = counts[key]
            record["n"] += 1
            record[verdict] += 1
            record["old_core"] += overlap
            if verdict != "unknown":
                record["diameter_agree"] += x["diameter"] == r["diameter"]
        require(
            overlap == bool(r["prior"])
            and (not overlap or x["core"] == prior[r["prior"]]["core"]),
            f"overlap differs from input group {k}",
        )
        if verdict in ("different", "unknown") or x.get("diameter") != r["diameter"]:
            print(
                "review",
                k,
                verdict,
                x.get("states"),
                x.get("diameter"),
                x.get("unknown"),
            )
    return {k: dict(v) for k, v in counts.items() if v}


def controls():
    require(compare("100000", "100001") == "different", "integer")
    require(compare("1.25e+10", "12500033000") == "rounded", "6-digit rounding")
    require(compare("1.25e+10", "12500061000") == "different", "stripped zeroes")
    sample = "No deadlock state exists\n-- specification FALSE is false\nsystem diameter: 7\nreachable states: 123 (2^6.9)\n"
    require(extract(sample) == {"states": "123", "diameter": 7}, "readout")
    for text in (
        sample.replace("false", "true"),
        sample + sample,
        sample + "fatal",
        sample.replace("No deadlock", "Deadlock"),
        sample.replace("123", "nan"),
        sample.replace("123", "inf"),
    ):
        try:
            extract(text)
        except ValueError:
            continue
        raise ValueError("mutant accepted")


def audit_orders(records, evidence):
    f = plan()["rows"]
    require(records.keys() == evidence.keys() == f.keys(), "order records")
    totals = Counter()
    by_size = {}
    for k, r in records.items():
        note = evidence[k]
        fields = {"core", "probe", "order", "log", "bits"}
        if "readout" in note:
            fields.update({"diameter", "readout"})
        require(set(note) == fields, "evidence fields")
        require(
            all(note[a] == r[a] for a in ("core", "probe", "order", "log")), "archive"
        )
        bits = note["bits"]
        require(
            set(bits) == {"state", "frozen", "input"}
            and all(type(x) is int and x > 0 for x in bits.values()),
            "bits",
        )
        n = f[k]["h"] + 1
        same_size = (bits, note["order"])
        require(by_size.setdefault(n, same_size) == same_size, "order by size")
        diameter = r.get("diameter")
        if "readout" in note:
            require(
                note["readout"] == "inf (2^inf) out of inf (2^inf)"
                and r.get("unknown") == "response"
                and not r["exit"]
                and not r["timeout"],
                "non-finite readout",
            )
            diameter = note["diameter"]
            totals["inf"] += 1
        if diameter is not None:
            totals["reported_diameter"] += 1
            require(diameter == f[k]["diameter"], k)
    require(totals["reported_diameter"] == len(f), "missing archived diameter")
    for n, (bits, _) in sorted(by_size.items()):
        print(
            n,
            bits,
            "state+frozen",
            bits["state"] + bits["frozen"],
            "order rows",
            sum(bits.values()),
        )
    print(dict(totals))


if __name__ == "__main__":
    import json

    require(json.loads(json.dumps(forecast())) == plan(), "registration mismatch")
    controls()
    require(sys.argv[1:] in ([], ["--small"]), "expected --small or no options")
    combined = {}
    for pool in ("small",) if len(sys.argv) > 1 else ("small", "large"):
        rows = read((HERE / (pool + ".json")).read_bytes())
        report = summarize(pool, rows)
        combined.update(rows["rows"])
        print(pool, report)
        require(
            not report["total"].get("different")
            and report["total"].get("diameter_agree", 0)
            == len(rows["rows"]) - report["total"].get("unknown", 0),
            "mismatch",
        )
    if len(sys.argv) == 1:
        audit_orders(combined, read((HERE / "evidence.json").read_bytes()))
