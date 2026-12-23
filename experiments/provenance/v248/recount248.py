"""Reconcile each selected operation with its original receipt probe and oracle."""

import json
import re
import sys
from collections import Counter
from pathlib import Path

from check248 import COLS, PIN, bits, data, encode, read, registry, require, sha

P = Path(__file__).parent / "answers.jsonl"


def decode(raw):
    require(raw["registry"] == PIN, "registry")
    out = {}
    for k, row in raw["rows"].items():
        require("unknown" not in row and row["different"] == [], k)
        require(set(row["ms"]) == {"compile", "normal", "safety", "focus"}, k)
        out[k] = [row["answer"], row["witness"], row["archive"]]
    return out


def score(rows, compare=None):
    table = registry()
    meta, prior = data()
    require(sha(encode(table)) == PIN and table.keys() == prior.keys(), "registry")
    counts = Counter()
    for key, case in table.items():
        for i, (q, expected) in enumerate(case["routes"]):
            k = f"{key}-{i}"
            answer, witness, digest = rows[k]
            require(re.fullmatch("[0-9a-f]{64}", digest), k)
            require(
                answer == bits(expected) == bits(list(prior[key][2][i].values())), k
            )
            require((witness is not None) == (answer[1] == "1"), k)
            if witness is not None:
                path, obj, saved, received = witness
                require(
                    path == f"path_{q['to_job']}_{q['from_job']}"
                    and re.fullmatch(r"object_[0-9]+", obj)
                    and 0 < saved < received,
                    k,
                )
            for name, flag in zip(COLS, answer, strict=True):
                counts[name] += int(flag)
    require(len(rows) == sum(len(r["routes"]) for r in table.values()) == 1646, "size")
    if compare:
        actual = decode(compare)
        require(
            actual.keys() == rows.keys()
            and compare["meta"]["solver"] == meta["solver"],
            "raw",
        )
        for k, (a, w, _) in actual.items():
            require(a == rows[k][0] and (w or [])[:2] == (rows[k][1] or [])[:2], k)
    return dict(counts)


def record(paths):
    revisions = ["4eb199c", "382cff1", "dffe805"]
    runs = {}
    for rev, p in zip(revisions, paths, strict=True):
        blob = Path(p).read_bytes()
        raw = read(blob)
        rows = decode(raw)
        runs[rev] = {**raw["meta"], "results": sha(blob), "counts": score(rows, raw)}
    require(len({r["binary"] for r in runs.values()}) == 3, "versions")
    with P.open("x") as f:
        print(json.dumps(runs), file=f)
        for k, v in sorted(rows.items()):
            print(json.dumps([k, *v], separators=(",", ":")), file=f)


def main():
    first, *lines = P.read_bytes().splitlines()
    runs = read(first)
    rows = {k: v for k, *v in map(read, lines)}
    require(len(lines) == len(rows) and len(runs) == 3, "inventory")
    c = score(rows)
    require(all(c == r["counts"] for r in runs.values()), "counts")
    for p in sys.argv[1:]:
        raw = read(Path(p).read_bytes())
        require(score(rows, raw) == c, p)
    print(len(rows), "rules", len(rows) * len(COLS), "answers", c)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--record"]:
        sys.argv.pop(1)
        record(sys.argv[1:])
    main()
