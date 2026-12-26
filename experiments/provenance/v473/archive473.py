"""Keep index, full measured answer vector, model hash and question count for each control."""

import gzip
import sys
from collections import Counter
from pathlib import Path

from controls473 import (
    SIZE,
    TOOLS,
    TOTAL,
    D,
    encode,
    indices,
    open_forecast,
    read,
    require,
    sha,
    sources,
    verify,
)


def pack(root):
    reference = open_forecast(root)
    for g in ("pilot", "rest"):
        folder = root / g
        info = read((folder / "report.json").read_bytes())
        compact = []
        seconds = 0.0
        sums = Counter()
        issues = []
        marks = []
        stats = Counter()
        selected = indices(g)
        for n in range(0, len(selected), SIZE):
            blob = (folder / f"{n:06d}.json.gz").read_bytes()
            marks.append(sha(blob))
            batch = read(gzip.decompress(blob))
            part, errors = verify(batch, reference, selected[n : n + SIZE])
            seconds += batch["duration"]
            sums.update(part)
            issues.extend(errors)
            for row in batch["rows"]:
                if row[2] != "ok":
                    compact.append([row[0], None, None, None])
                else:
                    compact.append([row[0], row[3], row[4], row[8]])
                    stats["max_verify_ms"] = max(stats["max_verify_ms"], row[9])
                    stats["peak_bytes"] = max(stats["peak_bytes"], row[10])
                    stats["total_ms"] += round(row[9])
        require(
            info["counts"] == dict(sums)
            and issues == info["issues"]
            and round(seconds, 3) == info["seconds"]
            and info["batches"] == marks,
            "archive",
        )
        doc = {
            "rows": compact,
            "measurements": dict(stats),
            "sha": sha(encode(compact)),
            "summary": info,
        }
        with (D / f"{g}.json.gz").open("xb") as f:
            f.write(gzip.compress(encode(doc), mtime=0))


def measured():
    rows = [None] * TOTAL
    hashes = [None] * TOTAL
    totals = Counter()
    for g in ("pilot", "rest"):
        doc = read(gzip.decompress((D / f"{g}.json.gz").read_bytes()))
        info = doc["summary"]
        require(
            info["stage"] == g
            and info["tools"] == TOOLS
            and info["files"] == sources()
            and doc["sha"] == sha(encode(doc["rows"])),
            "inventory",
        )
        counts = Counter()
        for i, (j, bits, h, n) in zip(indices(g), doc["rows"], strict=True):
            require(i == j, "indices")
            counts["inputs"] += 1
            if bits is None:
                require(h is n is None, "unknown")
                counts["unknown"] += 1
                continue
            require(
                len(bits) == 75
                and set(bits) <= {"0", "1"}
                and len(bytes.fromhex(h)) == 32
                and n >= 131,
                "data",
            )
            rows[i] = bits
            hashes[i] = h
            counts.update(complete=1, queries=n, compared=75)
        require(all(info["counts"][k] == v for k, v in counts.items()), g)
        totals.update(counts)
    return rows, hashes, totals


if __name__ == "__main__":
    if len(sys.argv) > 1:
        pack(Path(sys.argv[1]))
    data, hashes, totals = measured()
    print(totals, len(set(hashes) - {None}))
