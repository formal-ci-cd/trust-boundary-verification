"""Aggregate invariant/activation separately. Reject missing, truncated and substituted evidence."""

import json
import sys
import tarfile
from collections import Counter
from pathlib import Path

from consistency import COMMAND, decode
from edge import sha as hash_bytes
from levels import save
from cohort_v3 import digest, load


def validate(ok, reason):
    if not ok:
        raise ValueError(reason)


def logs(archive, records):
    table = {}
    with tarfile.open(archive, "r:gz") as t:
        for m in t:
            if m.isdir():
                continue
            path = m.name.removeprefix("./")
            validate(
                m.isfile() and path not in table and m.size < 128 * 1024**2, "unsafe or duplicate"
            )
            table[path] = t.extractfile(m).read()
    validate(
        set(table)
        == {str(r["id"]) + "/" + part for r in records for part in ("status", "solver.log")},
        "missing data",
    )
    return table


def summarize(local, archive):
    records = load(local / "records.json")
    validate(len(records) == len({r["id"] for r in records}) == 107, "cohort changed")
    validate(
        digest(local / "SHA256SUMS")
        == "8bc45d580a201818160b595aea063b14dbbc802fc8629e3110dfbf21182afe0b",
        "wrong input manifest",
    )
    validate((local / "commands").read_bytes() == COMMAND, "different command")
    for line in (local / "SHA256SUMS").read_text().splitlines():
        h, name = line.split()
        validate(digest(local / name) == h, "different input")
    totals = Counter()
    for r in records:
        validate(digest(local / (str(r["id"]) + ".smv")) == r["model"], "model mismatch")
        totals.update(r["types"])
    table = logs(archive, records)
    codes = Counter()
    results = Counter()
    evidence = []
    for r in records:
        key = str(r["id"])
        timing, hashline = table[key + "/status"].decode().splitlines()
        code, seconds = map(int, timing.split())
        data = table[key + "/solver.log"]
        validate(hash_bytes(data) == hashline.split()[0], "log drift")
        answer = decode(data, code)
        codes[code] += 1
        results[answer["invariant"], answer["existence"]] += 1
        evidence.append(
            dict(id=r["id"], code=code, seconds=seconds, log=hash_bytes(data), **answer)
        )
    counts = dict(
        models=len(records),
        objects=dict(totals),
        same_smv=sum(r["original"] for r in records),
        codes={str(k): v for k, v in codes.items()},
        invariant=dict(Counter(r["invariant"] for r in evidence)),
        existence=dict(Counter(r["existence"] for r in evidence)),
        joint={x + "/" + y: c for (x, y), c in results.items()},
        sha256=digest(archive),
        commands=hash_bytes(COMMAND),
    )
    return counts, evidence


def inductive(root, counts, original):
    from induction import COMMAND as bound
    from induction import augment, parse

    local = root / "strength"
    records = load(root / "invariants/records.json")
    archive = root / "strength-traces.tgz"
    table = logs(archive, records)
    validate(
        digest(local / "SHA256SUMS")
        == "e32ca653daa460a06aa0d2eaa0873f374035ba1622eedcf9335f1065d9af6039",
        "wrong second manifest",
    )
    validate((local / "commands").read_bytes() == bound, "different request")
    for line in (local / "SHA256SUMS").read_text().splitlines():
        h, name = line.split()
        validate(digest(local / name) == h, "different input")
    evidence = []
    for r, old in zip(records, original, strict=True):
        key = str(r["id"])
        validate(old["id"] == r["id"], "order")
        expected = augment((root / "invariants" / (key + ".smv")).read_text())
        validate((local / (key + ".smv")).read_text() == expected, "property or transition drift")
        timing, hashline = table[key + "/status"].decode().splitlines()
        code, seconds = map(int, timing.split())
        data = table[key + "/solver.log"]
        validate(hash_bytes(data) == hashline.split()[0], "wrong log")
        answer = parse(data, code)
        validate(not (old["invariant"] == "counterexample" and answer == "proved"), "contradiction")
        combined = "proved" if "proved" in (old["invariant"], answer) else old["invariant"]
        evidence.append(
            dict(
                id=r["id"],
                code=code,
                seconds=seconds,
                log=hash_bytes(data),
                inductive=answer,
                combined=combined,
                existence=old["existence"],
            )
        )
    return dict(
        original=counts,
        induction=dict(
            invariant=dict(Counter(r["inductive"] for r in evidence)),
            codes={str(k): n for k, n in Counter(x["code"] for x in evidence).items()},
            seconds=sum(r["seconds"] for r in evidence),
            sha256=digest(archive),
            commands=hash_bytes(bound),
        ),
        combined=dict(Counter(r["combined"] for r in evidence)),
        combined_joint=dict(Counter(r["combined"] + "/" + r["existence"] for r in evidence)),
    ), evidence


if __name__ == "__main__":
    base = Path(sys.argv[1])
    counts, initial = summarize(base / "invariants", base / "save-traces.tgz")
    summary, additional = inductive(base, counts, initial)
    print(json.dumps(summary))
    if len(sys.argv) == 3:
        out = Path(sys.argv[2])
        out.mkdir()
        save(out / "summary.json", summary)
        save(out / "initial.json", initial)
        save(out / "additional.json", additional)
    else:
        validate(
            summary == load(Path(__file__).with_name("consistency-results.json")), "summary drift"
        )
