"""Reconcile shorter-horizon activation attempts and a larger process stack.
Retries never add to the number of inputs. Keep inconclusive results unresolved.
"""

from collections import Counter
from pathlib import Path
import sys

from activation import activation, request
from cohort_v3 import digest, load
from consistency_audit import logs, validate
from consistency_followup import follow
from edge import sha
from levels import save
from receipt import COMMAND, decode
from receipt_audit import audit
from xeon_audit import files


def shorter(root):
    first, trials = follow(root)
    validate(
        first == load(Path(__file__).with_name("consistency-additional.json")),
        "changed previous answers",
    )
    ids = sorted(i for i, d in trials.items() if d["status"] == "unknown")
    validate(ids == [238, 343], "retry subset")
    source = root / "shorter"
    validate(
        digest(source / "SHA256SUMS")
        == "98217e70579210d646c723535ec547d293841801a0c46a8b29d2708e9217ce05",
        "shorter batch",
    )
    for line in (source / "SHA256SUMS").read_text().splitlines():
        h, name = line.split()
        validate(digest(source / name) == h, "shorter input changed")
    validate((source / "commands").read_bytes() == request(12), "changed query")
    data = logs(root / "short-traces.tgz", [dict(id=i) for i in ids])
    summary = Counter(first["comparison"])
    results = []
    for i in ids:
        validate(
            digest(source / f"{i}.smv") == digest(root / "invariants" / f"{i}.smv"), "changed model"
        )
        raw = data[f"{i}/solver.log"]
        status, checksum = data[f"{i}/status"].decode().splitlines()
        validate(sha(raw) == checksum.split()[0], "activation trace digest")
        code, sec = map(int, status.split())
        result = activation(raw, code, 12)
        if result == "present":
            summary["proved/unknown"] -= 1
            summary["proved/present"] += 1
        results.append(dict(code=code, seconds=sec, status=result, sha256=sha(raw)))
    return dict(attempts=results, combined=dict(summary))


def stack(root):
    parts = files(root / "order-retry.tgz", {"commands", "solver.log", "stats"})
    validate(parts["commands"] == COMMAND, "receipt query")
    validate(
        digest(root / "whole/238.smv")
        == "5f45d659dc9c2738969a6de2fb1d7391ae9d2dd97ead6bbf052e792057d6ab5a",
        "stack retry model",
    )
    raw = parts["solver.log"]
    status, peak, checksum = parts["stats"].decode().splitlines()
    code, sec = map(int, status.split())
    validate(sha(raw) == checksum.split()[0], "stack retry log digest")
    return dict(
        code=code, seconds=sec, peak_cgroup_bytes=int(peak), sha256=sha(raw), **decode(raw, code)
    )


def reconcile(root):
    receipt, rows = audit(root)
    validate(receipt == load(Path(__file__).with_name("receipt-results.json")), "receipt drift")
    (failed,) = [r for r in rows["whole"] if r["code"] == 139]
    validate(
        failed["id"] == 238 and failed["invariant"] == failed["existence"] == "unknown",
        "wrong retry",
    )
    attempt = stack(root)
    updated = Counter(receipt["whole"]["joint"])
    updated["unknown/unknown"] -= 1
    updated[attempt["invariant"] + "/" + attempt["existence"]] += 1
    return dict(activation=shorter(root), stack=attempt, object_joint=dict(updated))


if __name__ == "__main__":
    summary = reconcile(Path(sys.argv[1]))
    if len(sys.argv) > 2:
        save(Path(sys.argv[2]), summary)
    else:
        validate(load(Path(__file__).with_name("retry-results.json")) == summary, "retry drift")
    print(summary)
