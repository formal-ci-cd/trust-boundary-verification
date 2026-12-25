"""Verify archived terminal observations against the measured graph, query and pairing ledgers."""

import lzma
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from project401 import D, analyze, decode, need, normalize, read, sha


def validate(key, txt, info, stamps):
    row = read(txt)
    need(
        row["model"] == stamps[2]
        and row["probe"] == stamps[3]
        and row["summary"]["projection"] == stamps[-1],
        "ledger match",
    )
    need(decode(row, info[2]) == info[3], key)
    return 1


def check(d, e, small, extended):
    root = "pilot" if small else "full"
    table = read(lzma.decompress((e / "ledger.json.xz").read_bytes()))
    meta = read((e / "summary.json").read_bytes())
    need(set(meta["files"]) == {"ledger.json.xz", "graphs.jsonl.xz"}, "file list")
    for path, digest in meta["files"].items():
        need(sha((e / path).read_bytes()) == digest, "archive")
    data = read(lzma.decompress((d / "projections.json.xz").read_bytes()))
    note = read((d / "summary.json").read_bytes())
    need(note["counts"] == dict(analyze(data, small)["counts"]), "recount")
    need(data.keys() == table["models"].keys(), "keys")
    for k, (packet, graph, receipts, tuples) in data.items():
        need(table["models"][k][:2] == [packet, graph], "trial identity")
        need(
            len(receipts) == 2
            and set(receipts) == {f"object_receipt_{i}_pr_restored" for i in range(2)},
            "two links",
        )
        need(
            tuples
            and tuples == sorted(set(tuples))
            and all(len(v) == 14 for v in tuples),
            "joint values",
        )
    counts = {}
    for k, r in table["pairs"].items():
        x, y = k.split("/")
        equal = normalize(data[x][3]) == normalize(data[y][3])
        both = r[3][0] == r[3][2] == 0
        tag = (x[-5:], equal, both)
        counts[tag] = counts.get(tag, 0) + 1
    print(root, len(data), counts, flush=True)
    if extended:
        n = 0
        with (
            ProcessPoolExecutor(4) as pool,
            lzma.open(e / "graphs.jsonl.xz", "rb") as stream,
        ):
            work = []
            for k, row in zip(sorted(data), stream, strict=True):
                work.append(pool.submit(validate, k, row, data[k], table["models"][k]))
                if len(work) >= 200:
                    n += sum(f.result() for f in work)
                    work.clear()
            n += sum(f.result() for f in work)
        need(n == len(data), "verified")
        print(n, "joint projections re-extracted", flush=True)


if __name__ == "__main__":
    d, e = (
        map(Path, sys.argv[1:3])
        if len(sys.argv) >= 3 and not sys.argv[1].startswith("--")
        else (D, D.parent / "v398")
    )
    check(d, e, "--pilot" in sys.argv, "--extended" in sys.argv)
