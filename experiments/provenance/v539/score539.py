"""Recount the fixed controls; preserve incomplete cases, never coerce them to negatives."""

import json
import math
import re
import statistics
import sys
from collections import Counter

from design539 import VARIANTS, D, V, ensure, key, sha, validate


def load(p):
    def unique(items):
        x = dict(items)
        ensure(len(items) == len(x), "duplicate key")
        return x

    return json.loads(p.read_bytes(), object_pairs_hook=unique)


def stats(values):
    v = sorted(values)
    ensure(all(x > 0 and math.isfinite(x) for x in v), "timing")
    return {
        "median": round(statistics.median(v), 3),
        "p95": round(v[math.ceil(0.95 * len(v)) - 1], 3),
        "max": round(max(v), 3),
    }


def score(raw, normal, timed):
    reg = validate()
    base = load(V / "v531/records.json")
    ensure(
        raw["registration"] == sha((D / "frozen.json").read_bytes())
        and all(raw[k] == base[k] for k in ("compiler", "solver")),
        "provenance",
    )
    rows = raw["rows"]
    ensure(reg.keys() == rows.keys() == normal.keys() == timed.keys(), "case coverage")
    grades = Counter()
    diags = Counter()
    rss = []
    count = 0
    mismatches = []
    for k, r in rows.items():
        label = "external" if k.endswith("1") else "internal"
        expected = reg[k]["expected"]
        diags.update(r.get("diagnostics", []))
        if r["status"] not in ("completed-with-unknown-coverage", "completed"):
            ensure(r["status"] in ("unknown", "rejected"), k)
            grades[label + "/unresolved"] += 1
            continue
        ensure(
            all(
                type(t.get(field)) in (int, float)
                and math.isfinite(t[field])
                and t[field] > 0
                for t in (normal[k], timed[k])
                for field in ("compile_ms", "verify_ms")
            ),
            "missing or invalid timing",
        )
        ensure(all(re.fullmatch("[0-9a-f]{64}", r[x]) for x in ("smv", "probe")), k)
        ensure(
            r["objects"]
            == (1 if k.split("-")[0] in ("once", "omitted", "empty") else 2),
            k,
        )
        values = r["reach"]
        ensure(
            expected.keys() == values.keys()
            and all(type(x) is bool for x in values.values()),
            k,
        )
        for n in values:
            if values[n] != expected[n]:
                mismatches.append([k, n])
        for n in ("restored", "external", "boundary"):
            grade = ("T" if expected[n] == values[n] else "F") + (
                "P" if values[n] else "N"
            )
            grades[f"{label}/{n}/{grade}"] += 1
        grades[label + "/tuple"] += int(
            values["terminal_tuple"] and not values["different_tuple"]
        )
        count += len(values)
        calls = timed[k]["solver"]
        ensure(
            len(calls) == 3
            and all(
                type(t["exit"]) is int
                and t["exit"] == 0
                and type(t["bytes"]) is int
                and t["bytes"] > 0
                for t in calls
            ),
            k,
        )
        rss.append(max(t["bytes"] for t in calls) / 1048576)
    return {
        "settings": len(reg),
        "answers": count,
        "unique_yaml": len(
            {(v["sha"]["source.yml"], v["sha"]["reader.yml"]) for v in reg.values()}
        ),
        "grades": dict(grades),
        "discrepancies": mismatches,
        "diagnostics": dict(diags),
        "rss_mib": stats(rss),
        **{
            n: stats([r[n] for r in normal.values() if n in r])
            for n in ("compile_ms", "verify_ms")
        },
    }


def table(raw, static):
    reg = validate()
    rows = raw["rows"]
    ref = load(V / "v533/records.json")
    ensure(
        all(
            static[n] == ref[n] for n in ("rules", "codeql", "pack", "zizmor", "image")
        ),
        "profiles",
    )
    lines = [
        "sender\tchange\texpected_receipt\trestored\texpected_boundary\tboundary\tcodeql_default\tcodeql_extended\tzizmor"
    ]
    expected = set()
    for mode in ("once", "warn", "conflict", "post"):
        for change, bits in VARIANTS.items():
            k = key(mode, "either", *bits, True)
            expected.add(k)
            ensure(
                k in static["records"] and k in static["inputs"], "missing static row"
            )
            obs = static["records"][k]
            ensure(
                static["inputs"][k]["hashes"]
                == {n: b for n, b in reg[k]["sha"].items() if n.endswith(".yml")},
                k,
            )
            ensure(
                set(obs["alerts"])
                == set(obs["sarif"])
                == {"default", "broad", "zizmor"}
                and all(re.fullmatch("[0-9a-f]{64}", v) for v in obs["sarif"].values()),
                k,
            )
            pred = reg[k]["expected"]
            actual = {}
            if rows[k]["status"] in ("completed-with-unknown-coverage", "completed"):
                actual = rows[k]["reach"]
                ensure(
                    actual.keys() == pred.keys()
                    and all(type(v) is bool for v in actual.values()),
                    k,
                )
            verdicts = [
                int(s[n]) if n in s else "unknown"
                for n in ("restored", "boundary")
                for s in (pred, actual)
            ]
            counts = [len(obs["alerts"][t]) for t in ("default", "broad", "zizmor")]
            lines.append("\t".join(map(str, [mode, change, *verdicts, *counts])))
    ensure(
        static["inputs"].keys() == static["records"].keys() == expected,
        "static population",
    )
    return "\n".join(lines) + "\n"


def store(p, data, create):
    if create:
        with p.open("xb") as f:
            f.write(data)
    else:
        ensure(data == p.read_bytes(), p.name)


if __name__ == "__main__":
    create = sys.argv[1:] == ["--record"]
    raw = load(D / "measure.json")
    summary = score(raw, load(D / "normal.json"), load(D / "timed.json"))
    print(summary)
    store(
        D / "summary.json",
        (json.dumps(summary, indent=2, sort_keys=True) + "\n").encode(),
        create,
    )
    t = table(raw, load(D / "static.json"))
    store(D / "comparison.tsv", t.encode(), create)
