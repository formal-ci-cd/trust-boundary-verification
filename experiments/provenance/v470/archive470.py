"""Compact actual answers in input order. Keep model digests and indices distinct from forecast."""

import gzip
import sys
from collections import Counter
from pathlib import Path

from trial470 import (
    GROUP,
    TOOLS,
    TOTAL,
    D,
    encode,
    ids,
    origins,
    read,
    registry,
    require,
    sha,
    validate_batch,
)


def collect(root):
    reference = registry(root)
    compact = []
    for g in ("pilot", "rest"):
        folder = root / g
        doc = read((folder / "report.json").read_bytes())
        require(
            doc["stage"] == g
            and doc["registration"] == origins()
            and doc["tools"] == TOOLS,
            "header",
        )
        rows = ids(g)
        times = 0
        marks = []
        totals = Counter()
        errors = []
        stats = Counter()
        for j in range(0, len(rows), GROUP):
            path = folder / f"{j:06d}.json.gz"
            duration, record, issues = validate_batch(
                path, rows[j : j + GROUP], reference
            )
            times += duration
            errors.extend(issues)
            totals.update(record)
            raw = path.read_bytes()
            marks.append(sha(raw))
            r = read(gzip.decompress(raw))
            for row in r["rows"]:
                i, _, status = row[:3]
                if status != "ok":
                    compact.append([i, None, None, None])
                else:
                    _, _, _, bits, model, _, _, _, count, duration_ms, rss = row
                    compact.append([i, bits, model, count])
                    stats["peak_bytes"] = max(stats["peak_bytes"], rss)
                    stats["max_ms"] = max(stats["max_ms"], duration_ms)
                    stats["total_ms"] += round(duration_ms)
        require(
            doc["batches"] == marks
            and doc["issues"] == errors
            and doc["counts"] == dict(totals)
            and doc["seconds"] == round(times, 3),
            "ledger",
        )
        compact.sort()
        report = {
            "ledger_sha": sha((folder / "report.json").read_bytes()),
            "rows_sha": sha(encode(compact)),
            "measurements": dict(stats),
            "summary": doc,
        }
        dump = D / f"{g}.json.gz"
        with dump.open("xb") as f:
            f.write(gzip.compress(encode({"report": report, "rows": compact}), mtime=0))
        compact = []


def measured():
    rows = [None] * TOTAL
    hashes = [None] * TOTAL
    numbers = Counter()
    for g in ("pilot", "rest"):
        doc = read(gzip.decompress((D / f"{g}.json.gz").read_bytes()))
        report = doc["report"]
        summary = report["summary"]
        require(
            summary["stage"] == g
            and summary["registration"] == origins()
            and summary["tools"] == TOOLS
            and report["rows_sha"] == sha(encode(doc["rows"])),
            "binding",
        )
        counts = Counter()
        for row, i in zip(doc["rows"], ids(g), strict=True):
            idx, x, model, count = row
            require(idx == i, "order")
            counts["inputs"] += 1
            if x is None:
                counts["unanswered"] += 1
                require(model is count is None, "unanswered")
                continue
            require(
                len(x) == 75
                and set(x) <= {"0", "1"}
                and len(bytes.fromhex(model)) == 32
                and count >= 131,
                idx,
            )
            rows[i] = x
            hashes[i] = model
            counts.update(completed=1, compared=75, queries=count)
        require(
            all(counts[k] == summary["counts"].get(k, 0) for k in counts),
            "actual scope",
        )
        numbers.update(counts)
    return rows, hashes, numbers


if __name__ == "__main__":
    if len(sys.argv) == 2:
        collect(Path(sys.argv[1]))
    data, digests, totals = measured()
    print(totals, "distinct models", len(set(digests) - {None}))
