"""Counterbalanced reruns of one fixed pair for each path and run boundary."""

import hashlib
import json
import re
import shutil
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

from long_order import pack
from records import data, distribution
from study import PIN, check, decode, read, request, sha


def choose(root):
    check(sha(root / "relay/design.json") == PIN, "design")
    allrows = read(root / "relay/design.json")
    keys = [x for x in allrows if x.endswith("-forward-write")]
    check(len(keys) == 48, "selection")
    for b in range(4):
        for i, key in enumerate(
            sorted(keys, key=lambda x: hashlib.sha256(f"tbv-6-{b}-{x}".encode()).digest())
        ):
            flip = (b + sorted(keys).index(key)) % 2
            for j, meth in enumerate(["sat", "bdd"] if flip else ["bdd", "sat"]):
                yield 1 + 96 * b + 2 * i + j, key, meth


def main(root, d, mode):
    if mode == "prepare":
        d.mkdir()
    order = []
    files = []
    results = []
    measures = defaultdict(list)
    answers = Counter()
    for i, key, method in choose(root):
        origin = root / "first" / key
        original = read(origin / "result.json")
        inp = d / f"{i}.smv"
        cmd = d / f"{i}.in"
        if mode == "prepare":
            shutil.copyfile(origin / "test.smv", inp)
            cmd.write_bytes(
                (origin / (method + ".in")).read_bytes().replace(b"test.smv", b"model.smv")
            )
        props = re.findall(r"^  test_(\w+) := ", inp.read_text(), re.MULTILINE)
        check(
            len(props) == 9
            and cmd.read_bytes() == request(method, props).replace(b"test.smv", b"model.smv")
            and sha(inp) == original["model"],
            "identical inputs",
        )
        order.append(i)
        files.extend([inp, cmd])
        results.append((key, method, props, original[method]["answers"]))
    f = d / "order"
    if mode == "prepare":
        f.write_text("".join(str(n) + "\n" for n in order))
        pack(d, [f, *files])
        return
    check(list(map(int, f.read_text().splitlines())) == order, "order")
    check(
        (d / "SHA256SUMS").read_text()
        == "".join(sha(p) + "  " + p.name + "\n" for p in [f, *files]),
        "manifest",
    )
    for i, log, metric in data(d, order):
        key, method, names, expected = results[i - 1]
        if metric["exit"]:
            answers[method + "-incomplete"] += 1
            continue
        obs = decode(log, names)
        check(obs == expected, "Linux vs macOS")
        measures[key, method].append(metric["elapsed_ms"])
        answers[method + "-match"] += 1
    rows = {}
    for length in range(1, 4):
        times = [
            (median(v), median(measures[k, "sat"]))
            for (k, m), v in list(measures.items())
            if len(k.split("-")[0]) == length
            and m == "bdd"
            and len(v) == len(measures[k, "sat"]) == 4
        ]
        rows[length] = {
            "complete": len(times),
            "bdd_ms": distribution([x for x, y in times]),
            "sat_ms": distribution([y for x, y in times]),
            "sat_over_bdd": distribution([y / x for x, y in times]),
            "bdd_faster": sum(x < y for x, y in times),
        }
    report = {
        "pin": sha(d / "SHA256SUMS"),
        "runs": len(order),
        "counts": answers,
        "by_length": rows,
    }
    (d / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    print(report)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
