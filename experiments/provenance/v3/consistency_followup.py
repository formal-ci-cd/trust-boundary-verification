"""Keep time-limit retries separate. A bounded non-witness never supplies 'absent'."""

import sys
from collections import Counter
from pathlib import Path

from activation import activation, request
from edge import sha as hash_bytes
from levels import save
from cohort_v3 import digest, load
from consistency_audit import inductive, logs, summarize, validate
from induction import COMMAND, parse
from xeon_audit import files


def retry(root, src, record):
    parts = files(root / "induction-retry.tgz", {"stats", "commands", "solver.log"})
    validate(parts["commands"] == COMMAND, "changed induction command")
    s = parts["stats"].decode().splitlines()
    code, seconds = map(int, s[0].split())
    validate(hash_bytes(parts["solver.log"]) == s[-1].split()[0], "induction log drift")
    validate(
        digest(src / "238.smv")
        == "bd759b90efe275630b78e9eef0818e37c44b74031b0c9a124ac2a66fe2906d0e",
        "model drift",
    )
    validate(record["id"] == 238 and record["inductive"] == "unknown", "retry selection")
    return dict(
        status=parse(parts["solver.log"], code),
        code=code,
        seconds=seconds,
        peak_cgroup_bytes=int(s[1]) if len(s) > 2 else None,
        log=s[-1].split()[0],
    )


def follow(root):
    counts, raw = summarize(root / "invariants", root / "save-traces.tgz")
    paired, first = inductive(root, counts, raw)
    validate(paired == load(root / "combine/summary.json"), "initial data drift")
    pending = [x for x in first if x["combined"] == "unknown"]
    validate(len(pending) == 1, "wrong proof retries")
    proof = retry(root, root / "strength", pending[0])
    subset = [x for x in first if x["existence"] == "unknown"]
    validate(len(subset) == 11, "wrong presence retries")
    archive = root / "activation-traces.tgz"
    data = logs(archive, subset)
    local = root / "activation"
    validate(
        digest(local / "SHA256SUMS")
        == "bbc7abc7dbb7d9ef1888d9baf598cbbb31932ad161a23299e37bd14859a55447",
        "wrong model index",
    )
    validate((local / "commands").read_bytes() == request(32), "changed temporal question")
    for line in (local / "SHA256SUMS").read_text().splitlines():
        h, name = line.split()
        validate(digest(local / name) == h, "input changed")
    out = {}
    for row in subset:
        idx = row["id"]
        validate(
            digest(local / f"{idx}.smv") == digest(root / "invariants" / f"{idx}.smv"),
            "model mismatch",
        )
        timing, sign = data[f"{idx}/status"].decode().splitlines()
        body = data[f"{idx}/solver.log"]
        validate(hash_bytes(body) == sign.split()[0], "activation log drift")
        code, elapsed = map(int, timing.split())
        out[idx] = dict(
            status=activation(body, code, 32), code=code, seconds=elapsed, sha=hash_bytes(body)
        )
    joint = Counter()
    for row in first:
        consistent = row["combined"]
        active = row["existence"]
        if consistent == "unknown" and proof["status"] == "proved":
            consistent = "proved"
        if active == "unknown" and out[row["id"]]["status"] == "present":
            active = "present"
        joint[consistent + "/" + active] += 1
    summary = dict(
        proof=proof,
        activation=dict(Counter(v["status"] for v in out.values())),
        exit_codes={str(k): v for k, v in Counter(x["code"] for x in out.values()).items()},
        comparison=dict(joint),
        archive=digest(archive),
    )
    return summary, out


if __name__ == "__main__":
    root = Path(sys.argv[1])
    data, details = follow(root)
    if len(sys.argv) > 2:
        dest = Path(sys.argv[2])
        dest.mkdir()
        save(dest / "summary.json", data)
        save(dest / "detail.json", details)
    else:
        validate(
            data == load(Path(__file__).with_name("consistency-additional.json")),
            "follow-up failed",
        )
    print(data)
