"""Read the two measured gzip tables directly. Keep field and row identities separate."""

import gzip
import json
import math
import re
import sys
from collections import Counter
from hashlib import sha256

from predict386 import (
    HERE,
    JOB_LABELS,
    RULES,
    SCOPES,
    V,
    checkpoint,
    need,
    predictions,
    record,
    stamp_key,
)

SOLVER = "b10bbac81862fc079b95cd04fdbfd3352692e21950a81d00f155b4e7cc42252f"
FORECAST = "fb313ae28ffa276227a858bdba1f49acc8436649cde5f1fd55d4f796904cce8c"
SOURCES = {
    "direct": (
        "v375",
        "d7d1e428e111e6eeeb6a8ee7d56e577e1e27b9e66a5f3ddafd85f5a3d344fb08",
        "c5b3cc8aeb607b3db7635234f71fe3f1e4ce9417f5409a89ea90c0b25b72a020",
        "b3d6126f0db3176504c3c477b3f2f10b3a74c6d8aacfbaf073609f4d2e388575",
    ),
    "ancestors": (
        "v380",
        "58b445cc5dc280003638dd21b40edcb89370e353442a3c1194ae1f406eab837f",
        "1c122f539ade29ae48760d995a6acd4dd6695258f833004c05ecb34d480948ea",
        "a7b96fcd38a0c5914208364165043c712bd3415e97af5eb0ac60384ea8d9c180",
    ),
}
FIVE = ("mask", "sender_failed", "no_receipt", "success_receipt", "failure_receipt")
CORE = set(checkpoint(0, 0))
ALL = sorted(CORE | JOB_LABELS)
ITEMS = {
    "five": FIVE,
    "aggregate": sorted(CORE),
    "job": sorted(JOB_LABELS),
    "all48": ALL,
}


def read(raw):
    def unique(entries):
        d = dict(entries)
        need(len(d) == len(entries), "duplicate JSON key")
        return d

    return json.loads(raw, object_pairs_hook=unique)


def validate_record(k, row):
    need(re.fullmatch(r"[0-9a-f]{7}-[0-9a-f]-[AD]{4}[ADF]", k) and k[-5:] in RULES, k)
    need(type(row) is list and len(row) == 8, k)
    bits, model, metadata, probe, log, ms, rss, packet = row
    need(type(bits) is str and re.fullmatch("[01]{48}", bits), k)
    need(
        all(
            type(v) is str and re.fullmatch("[0-9a-f]{64}", v)
            for v in (model, metadata, probe, log, packet)
        ),
        k,
    )
    need(
        type(ms) in (int, float)
        and math.isfinite(ms)
        and ms > 0
        and type(rss) is int
        and rss > 0,
        k,
    )


def load(scope):
    name, digest, tool, pin = SOURCES[scope]
    path = HERE.parent / name
    # Only use the registration's column order and key. No expected answers or totals.
    meta = read((path / "expected.json").read_bytes())
    need(meta["labels"] == ALL and meta["digest"] == pin, "answer order")
    raw = (path / "results.json.gz").read_bytes()
    need(sha256(raw).hexdigest() == digest, "archive")
    data = read(gzip.decompress(raw))
    need(data["tools"] == [tool, SOLVER] and data["pin"] == pin, "measurement")
    rows = data["rows"]
    need(len(rows) == 53760, "population")
    for k, r in rows.items():
        validate_record(k, r)
    return {k: (r[0], r[1], r[3]) for k, r in rows.items()}


def decode(bits):
    q = dict(zip(ALL, (c == "1" for c in bits), strict=True))
    mask = sum(
        w
        for w, suffix in ((1, "only_no"), (2, "only_yes"), (4, "branch"))
        if q["no_boundary_outcome_saved_entry_" + suffix]
    )
    vals = (
        mask,
        int(any(q[f"j{i}_failed"] for i in V)),
        int(q["terminal_without_receipt"]),
        int(q["to_success"]),
        int(q["to_failure"]),
    )
    return vals, q


def features(v):
    mask, failed, absent, success, failure = v
    return {
        "rows": 1,
        "sender_failed": failed,
        "no_receipt": absent,
        "success_receipt": success,
        "failure_receipt": failure,
        "saved": int(bool(mask)),
        "branch": int(bool(mask & 4)),
        "separate_extra": int(bool(mask and failed and not failure)),
    }


def compare(tsv=False):
    raw = (HERE / "predictions.json").read_bytes()
    need(sha256(raw).hexdigest() == FORECAST, "prediction pin")
    forecast = read(raw)
    tables = {s: load(s) for s in SCOPES}
    hashes = {
        (s, side, table): sha256()
        for s in SCOPES
        for side in ("prediction", "observation")
        for table in ("five", "all48")
    }
    differences = {s: {name: Counter() for name in ITEMS} for s in SCOPES}
    details = []
    pair = {r: Counter() for r in RULES}
    changed_by_question = {r: Counter() for r in RULES}
    change_patterns = Counter()
    summary = {s: {r: Counter() for r in RULES} for s in SCOPES}
    examples = {}
    if tsv:
        print(
            "key",
            "mode",
            "predicted_five",
            "observed_five",
            "predicted48",
            "measured48",
            sep="\t",
        )
    count = 0
    for k, expected in predictions():
        mode = k[-5:]
        count += 1
        a, b = (tables[s].pop(k) for s in SCOPES)
        qa, qb = decode(a[0]), decode(b[0])
        for scope, actual in zip(SCOPES, (qa, qb), strict=True):
            want, p = expected[scope]
            got, q = actual
            summary[scope][mode].update(features(got))
            for side, v, values in (("prediction", want, p), ("observation", got, q)):
                hashes[scope, side, "five"].update(record(k, v))
                hashes[scope, side, "all48"].update(stamp_key(k, values))
            bad = {n for n in ALL if q[n] != p[n]}
            bad5 = {name for name, x, y in zip(FIVE, want, got, strict=True) if x != y}
            for name, wrong in (
                ("five", bad5),
                ("aggregate", bad & CORE),
                ("job", bad & JOB_LABELS),
                ("all48", bad),
            ):
                d = differences[scope][name]
                d["different_rows"] += int(bool(wrong))
                d["different_fields"] += len(wrong)
            if (bad or bad5) and len(details) < 10:
                details.append([k, scope, sorted(bad), sorted(bad5)])
            if tsv:
                print(
                    k,
                    scope,
                    "".join(map(str, want)),
                    "".join(map(str, got)),
                    "".join(str(int(p[t])) for t in ALL),
                    "".join(str(int(q[t])) for t in ALL),
                    sep="\t",
                )
        direct = qa[1]
        anc = qb[1]
        changed = {n for n in ALL if direct[n] != anc[n]}
        info = pair[mode]
        info.update(
            {
                "rows": 1,
                "raw_model_changed": int(a[1] != b[1]),
                "probe_changed": int(a[2] != b[2]),
                "five_changed": int(qa[0] != qb[0]),
                "aggregate_changed": int(bool(changed & CORE)),
                "job_changed": int(bool(changed & JOB_LABELS)),
                "either": int(bool(changed)),
                "total_fields_changed": len(changed),
            }
        )
        if changed:
            examples.setdefault(mode, k)
        if qa[0] != qb[0]:
            stamp = " -> ".join("".join(map(str, v)) for v in (qa[0], qb[0]))
            change_patterns[f"{mode} {stamp}"] += 1
        for n in changed:
            changed_by_question[mode][f"{n}:{int(direct[n])}->{int(anc[n])}"] += 1
    need(count == 53760 and not any(tables.values()), "record keys")
    for s in SCOPES:
        for table in ("five", "all48"):
            need(
                hashes[s, "prediction", table].hexdigest() == forecast[table][s],
                "frozen predictions",
            )
        for name, labels in ITEMS.items():
            differences[s][name]["fields"] = count * len(labels)
    return {
        "rows_per_scope": count,
        "inputs": {
            s: dict(
                zip(
                    ("source", "archive", "binary", "registration"),
                    SOURCES[s],
                    strict=True,
                )
            )
            for s in SCOPES
        },
        "solver": SOLVER,
        "answer_order": ALL,
        "graphs_vs_nusmv": differences,
        "sha256": {"_".join(k): h.hexdigest() for k, h in hashes.items()},
        "first_mismatches": details,
        "measured": summary,
        "between_experiments": pair,
        "five_order": FIVE,
        "posthoc_five_changes": change_patterns,
        "first_change": examples,
        "by_field": changed_by_question,
    }


if __name__ == "__main__":
    tsv = sys.argv[1:] == ["--rows"]
    data = compare(tsv)
    if not tsv:
        print(json.dumps(data, sort_keys=True, indent=2))
