"""Equal per-command budget on the remaining 88 receipt questions."""

import json
import shutil
import sys
from collections import Counter
from pathlib import Path

import alternative
from resolve import V8, V11, check, data, read, sha

# isort: split
from long_order import pack
from records import distribution


def commands():
    return [
        alternative.REQUEST,
        alternative.SIFT.replace(
            b'check_invar -p "!v3_received"', b'check_invar -s backward -p "!v3_received"'
        ),
    ]


def run(root, mode):
    wd = root / "paired"
    if mode == "prepare":
        wd.mkdir()
    baseline = read(root / "final/internal.json")
    skip = {(v["group"], v["kind"], v["id"]) for v in read(root / "bdd/index.json")}
    members = read(V11 / "main/index.json")
    pairs = []
    for v in baseline:
        key = (v["group"], v["kind"], v["id"])
        if key in skip or v["kind"] == "save":
            continue
        if v["kind"] == "object":
            f = V8 / "both" / "bench" / v["group"] / "object" / (str(v["id"]) + ".smv")
        else:
            [j] = [
                i for i, x in enumerate(members) if x["id"] == v["id"] and x["group"] == v["group"]
            ]
            f = V11 / "main" / f"{j}.smv"
        check(v["result"] == "present" and sha(f) == v["model"], "previous result")
        pairs.append((key, f))
    check(len(skip) == 10 and len(pairs) == len({k for k, p in pairs}) == 88, "sample")
    pairs.sort(key=lambda x: (-x[1].stat().st_size, x[0]))
    ids = []
    files = []
    req = commands()
    for j, (key, f) in enumerate(pairs):
        for direction in (j % 2, 1 - j % 2):
            i = 2 * j + direction
            ids.append(i)
            target = wd / f"{i}.smv"
            query = wd / f"{i}.in"
            if mode == "prepare":
                shutil.copyfile(f, target)
                query.write_bytes(req[direction])
            check(sha(target) == sha(f) and query.read_bytes() == req[direction], "data")
            files.extend([target, query])
    seq = "".join(str(i) + "\n" for i in ids)
    files.insert(0, wd / "order")
    if mode == "prepare":
        (wd / "order").write_text(seq)
        pack(wd, files)
        return
    check(mode == "finish" and (wd / "order").read_text() == seq, "sequence")
    check(
        (wd / "SHA256SUMS").read_text() == "".join(sha(f) + "  " + f.name + "\n" for f in files),
        "manifest",
    )
    results = {}
    for i, log, rec in data(wd, ids):
        alternative.REQUEST = req[i % 2]
        value = alternative.verdict(log, rec["exit"])
        check(value != "absent", "opposite result")
        reason = (
            "answered"
            if value == "present"
            else "timeout"
            if rec["exit"] == 124
            else "memory"
            if b"memory" in log.lower()
            else "other"
        )
        results[i] = dict(**rec, verdict=value, reason=reason)
    (wd / "answers.json").write_text(json.dumps(results, indent=2))
    report = {"inputs": sha(wd / "SHA256SUMS"), "logs": sha(wd / "traces.tgz")}
    for g in ["dev", "confirm", "both"]:
        idx = [i for i, (k, p) in enumerate(pairs) if g == "both" or k[0] == g]
        table = Counter()
        for i in idx:
            table["-".join(results[i * 2 + bit]["verdict"] for bit in (0, 1))] += 1
        stats = report[g] = {"n": len(idx), "table": table}
        for bit, tag in enumerate(("default", "backward-sift")):
            trials = [results[i * 2 + bit] for i in idx]
            stats[tag] = {
                "reasons": Counter(v["reason"] for v in trials),
                "exits": Counter(v["exit"] for v in trials),
                "elapsed_ms": distribution(
                    [v["elapsed_ms"] for v in trials if v["verdict"] == "present"]
                ),
                "max_hwm": max(v["sampled_hwm_kib"] or 0 for v in trials),
            }
        shared = [k for k in idx if all(results[2 * k + i]["verdict"] == "present" for i in (0, 1))]
        elapsed = [(results[2 * k]["elapsed_ms"], results[2 * k + 1]["elapsed_ms"]) for k in shared]
        stats["both_answered"] = {
            "n": len(shared),
            "default_ms": distribution([a for a, b in elapsed]),
            "backward_sift_ms": distribution([b for a, b in elapsed]),
            "backward_sift_faster": sum(b < a for a, b in elapsed),
        }
        print(g, table)
    (wd / "summary.json").write_text(json.dumps(report, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2])
