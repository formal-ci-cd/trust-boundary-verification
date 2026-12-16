"""Recompute verdicts from complete NuSMV logs. Keep timeout, unknown and absence separate."""

import hashlib
import json
import re
import statistics
import sys
import tarfile
from collections import Counter
from pathlib import Path

from cohorts import REQUEST
from long_order import check, read, sha

# isort: split
from cohort import lines
from controls import decode
from trace_replay import inspect, steps


def distribution(values):
    if not values:
        return None
    ordered = sorted(values)
    return {
        "n": len(values),
        "median": statistics.median(ordered),
        "min": ordered[0],
        "max": ordered[-1],
        "p95": ordered[(len(ordered) * 95 - 1) // 100],
    }


def data(d, ids):
    expected = {f"./{i}/{key}" for i in ids for key in ["solver.log", "status", "rss-kib"]}
    with tarfile.open(d / "traces.tgz") as t:
        files = [m.name for m in t if m.isfile()]
        check(len(files) == len(expected) and set(files) == expected, "incomplete raw run")
        for i in ids:
            status, raw, rss = [
                t.extractfile(f"./{i}/{key}").read() for key in ("status", "solver.log", "rss-kib")
            ]
            code, elapsed, h, label = status.decode().split()
            check(label == "solver.log" and hashlib.sha256(raw).hexdigest() == h, "checksum")
            memory = [int(s.split()[1]) for s in rss.splitlines()]
            yield (
                i,
                raw,
                {
                    "exit": int(code),
                    "elapsed_ms": int(elapsed),
                    "sampled_hwm_kib": max(memory or [None]),
                    "raw": h,
                },
            )


def load_result(raw, code):
    text = raw.decode(errors="replace").replace("NuSMV > ", "")
    bits = re.findall(
        r"^Number of bits: (\d+) \((\d+) frozen, (\d+) input, (\d+) state\)", text, re.MULTILINE
    )
    if (
        code
        or len(bits) != 1
        or len(re.findall(r"^FINISHED *$", text, re.MULTILINE)) != 1
        or re.search(
            r"error|undefined|aborting|not well typed|unknown command", text, re.IGNORECASE
        )
    ):
        return {"load": "unknown"}
    total, frozen, inp, state = map(int, bits[0])
    check(total == frozen + inp + state, "bit count")
    return {"load": "accepted", "bits": total, "frozen": frozen, "inputs": inp, "state": state}


def first_receipt(model, raw, entries, k=None):
    depth, n = inspect(model, raw, k)
    state = next(x for i, x in enumerate(steps(raw, k)) if i == depth)
    names = [name for name in entries if state[name] == "TRUE"]
    check(len(names) == n, "first transfer")
    return {"depth": depth, "simultaneous": n, "labels": sorted({entries[name] for name in names})}


def verify(root, kind):
    orig = read(root / "inputs.json")
    check(
        sha(root / "reports.jsonl") == orig["rows"] and sha(root / "sites.jsonl") == orig["sites"],
        "rows",
    )
    rows = lines(root / "reports.jsonl")
    check([r["id"] for r in rows] == list(range(500)), "sample")
    d = root / kind
    ids = [int(x) for x in (d / "order").read_text().splitlines()]
    check(
        len(set(ids)) == len(ids) > 0
        and set(ids) == {r["id"] for r in rows if kind in r["solver"]},
        "targets",
    )
    check((d / "commands").read_bytes() == REQUEST[kind], "formula")
    files = [d / "commands", d / "order", *[d / f"{i}.smv" for i in ids]]
    check(
        (d / "SHA256SUMS").read_text() == "".join(sha(f) + "  " + f.name + "\n" for f in files),
        "manifest",
    )
    records = {}
    for i, raw, row in data(d, ids):
        f = d / f"{i}.smv"
        check(sha(f) == rows[i]["solver"][kind], "instrumentation")
        if kind == "load":
            row.update(load_result(raw, row["exit"]))
        else:
            answer = decode(kind, raw, row["exit"])
            if row["exit"]:
                answer["existence"] = "unknown"
            row.update(answer)
            if row["existence"] == "present":
                if kind == "object":
                    row.update(first_receipt(f.read_text(), raw, rows[i]["graph"]["entries"]))
                else:
                    probe = raw.decode().split("LIVE")[-1].split("COMPLETE")[0]
                    check(
                        re.search(r"^ +object_\d+ = TRUE *$", probe, re.MULTILINE),
                        "no saved object",
                    )
                    row["depth"] = probe.count("-> State:") - 1
                    check(row["depth"] > 0, "initial save")
        records[i] = row
    report = {
        "n": len(ids),
        "pin": sha(d / "SHA256SUMS"),
        "archive": sha(d / "traces.tgz"),
        "exits": Counter(x["exit"] for x in records.values()),
    }
    for metric in ["elapsed_ms", "sampled_hwm_kib", "bits", "state", "depth"]:
        report[metric] = distribution(
            [x[metric] for x in records.values() if x.get(metric) is not None]
        )
    for verdict in ["load"] if kind == "load" else ["invariant", "existence"]:
        report[verdict] = Counter(r[verdict] for r in records.values())
    if kind == "object":
        report["first"] = Counter(label for r in records.values() for label in r.get("labels", []))
    (d / "records.json").write_text(json.dumps(records, indent=2) + "\n")
    (d / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    print(root.name, kind, report)
    return report


if __name__ == "__main__":
    verify(Path(sys.argv[1]), sys.argv[2])
