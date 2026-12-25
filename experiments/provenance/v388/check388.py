"""Reconcile the fresh hash stream with each original input, then count reusable answers."""

import gzip
import io
import json
import math
import re
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

from replay388 import (
    BINARY,
    HERE,
    MODES,
    WORKERS,
    V,
    keys,
    metadata,
    need,
    sha,
    template,
)

sys.path.insert(0, str(V / "v386"))
from audit386 import ALL, SCOPES, SOLVER, SOURCES, read, validate_record

FIELDS = ("model", "mapping", "probe")


def originals():
    labels, _ = metadata()
    need(ALL == labels, "label order")
    _, universe = keys("full")
    tables = {}
    for scope in SCOPES:
        source, digest, tool, pin = SOURCES[scope]
        b = (V / source / "results.json.gz").read_bytes()
        need(sha(b) == digest, source)
        d = read(gzip.decompress(b))
        need(d["tools"] == [tool, SOLVER] and d["pin"] == pin, source)
        table = d["rows"]
        need(sorted(table) == universe, source)
        for k, r in table.items():
            validate_record(k, r)
        tables[scope] = {k: r[:4] for k, r in table.items()}
    return tables


def old_line(tables, k):
    return [k, *[tables[s][k][1:] for s in SCOPES]]


def receipt_ok(info, stage, labels, count):
    need(
        info["phase"] == stage and info["bin"] == BINARY and info["workers"] == WORKERS,
        "execution",
    )
    need(info["pairs"] == count and info["compilations"] == 2 * count, "coverage")
    need(info["labels"] == sha(template.encode(labels)), "labels")
    need(math.isfinite(info["seconds"]) and info["seconds"] > 0, "time")
    for n in ("rows_sha", "file_sha"):
        need(re.fullmatch(r"[0-9a-f]{64}", info[n]), n)


def row_ok(observed, want):
    k, direct, ancestors = observed
    need(k == want[0], ("out-of-order, missing or duplicate", k, want[0]))
    for tag, hashes, target in zip(SCOPES, (direct, ancestors), want[1:], strict=True):
        need(len(hashes) == len(FIELDS), k)
        for label, actual, old in zip(FIELDS, hashes, target, strict=True):
            need(actual == old, (tag, k, label, old, actual))


def measured(root, tables, stage):
    """Actual per-row verification of a fresh replay, before retaining the compact receipts."""
    labels, panel = keys(stage)
    info = read((root / "run.json").read_bytes())
    receipt_ok(info, stage, labels, len(panel))
    raw = (root / "hashes.jsonl.gz").read_bytes()
    need(
        sha(raw) == info["file_sha"] and len(raw) == info["compressed_bytes"],
        "hash file",
    )
    stamp = sha256()
    with gzip.GzipFile(fileobj=io.BytesIO(raw), mode="rb") as records:
        for k, line in zip(panel, records, strict=True):
            stamp.update(line)
            row = read(line)
            need(template.encode(row) == line, k)
            row_ok(row, old_line(tables, k))
    need(stamp.hexdigest() == info["rows_sha"], "completed stream")
    return info


def reconstruct(receipts, tables):
    """Verify a compact commitment. The original 48-answer strings are not fresh solver output."""
    result = {
        "compiler": BINARY,
        "original_solver": SOLVER,
        "fresh_solver_runs": 0,
        "phases": {},
        "comparison": {},
        "prior": {
            s: dict(
                zip(
                    ("source", "archive", "binary", "registration"),
                    SOURCES[s],
                    strict=True,
                )
            )
            for s in SCOPES
        },
    }
    for stage in ("pilot", "full"):
        labels, panel = keys(stage)
        info = receipts[stage]
        receipt_ok(info, stage, labels, len(panel))
        stamp = sha256()
        roots = {s: {n: sha256() for n in FIELDS} for s in SCOPES}
        for k in panel:
            values = old_line(tables, k)
            stamp.update(template.encode(values))
            for scope, triple in zip(SCOPES, values[1:], strict=True):
                for name, h in zip(FIELDS, triple, strict=True):
                    roots[scope][name].update(f"{k} {h}\n".encode())
        need(stamp.hexdigest() == info["rows_sha"], stage + " commitment")
        result["phases"][stage] = {
            "matching_keys_per_scope": len(panel),
            "matching_full_probes": 2 * len(panel),
            "hash_stream_sha256": stamp.hexdigest(),
            "per_field_sha256": {
                s: {n: h.hexdigest() for n, h in v.items()} for s, v in roots.items()
            },
        }
    a, b = (tables[s] for s in SCOPES)
    boundary = labels.index("no_pr_artifact_boundary")
    changes = {rule: Counter() for rule in MODES}
    for k, x in a.items():
        y = b[k]
        need(x[3] != y[3] or x[0] == y[0], k + " equal input, different answers")
        changes[k[-5:]].update(
            {
                "pairs": 1,
                "models_differ": int(x[1] != y[1]),
                "maps_differ": int(x[2] != y[2]),
                "probes_differ": int(x[3] != y[3]),
                "answers_differ": int(x[0] != y[0]),
                "boundary_lost": int(x[0][boundary] == "1" and y[0][boundary] == "0"),
                "boundary_gained": int(x[0][boundary] == "0" and y[0][boundary] == "1"),
                "changed_fields": sum(i != j for i, j in zip(x[0], y[0], strict=True)),
            }
        )
    result["comparison"] = dict(changes)
    result["reusable_fields"] = len(a) * len(SCOPES) * len(ALL)
    return result


def save(path, obj):
    with path.open("x") as stream:
        json.dump(obj, stream, sort_keys=True, indent=2)
        stream.write("\n")


def main(args):
    tables = originals()
    if args and args[0] == "--pilot":
        info = measured(Path(args[1]), tables, "pilot")
        print(
            "pilot matched",
            info["compilations"],
            "compilations",
            round(info["seconds"] * 53760 / info["pairs"]),
            "projected seconds",
        )
        return
    if args:
        need(len(args) == 3 and args[0] in ("--publish", "--trial"), "usage")
        receipts = {
            g: measured(Path(path), tables, g)
            for g, path in zip(("pilot", "full"), args[1:], strict=True)
        }
        print("All fresh hashes compared row by row.")
    else:
        receipts = read((HERE / "receipts.json").read_bytes())
        print(
            "Checking committed aggregate hash streams against archived measurements."
        )
    result = reconstruct(receipts, tables)
    if args and args[0] == "--publish":
        save(HERE / "receipts.json", receipts)
        save(HERE / "results.json", result)
    need(read((HERE / "results.json").read_bytes()) == result, "published results")
    print(
        "probes matched",
        result["phases"]["full"]["matching_full_probes"],
        "reusable fields",
        result["reusable_fields"],
    )


if __name__ == "__main__":
    main(sys.argv[1:])
