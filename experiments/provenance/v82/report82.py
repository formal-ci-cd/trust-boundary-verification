"""Separate bounded witnesses and lack of a witness at one depth."""

from distance import DESIGN, MODELS, read, emit, require, digest
from pathlib import Path
from collections import Counter
import sys


def main(d, s):
    plan = read(s / "design.json")
    require(
        digest(s / "design.json") == DESIGN and digest(s / "models.json") == MODELS,
        "models",
    )
    meta = read(s / "models.json")
    sizes = {}
    for phase in ("hit", "short", "miss"):
        file = d / phase / "results.json"
        rows = read(file)
        counts = Counter()
        lengths = Counter()
        total = 0
        peak = 0
        missing = []
        required = {
            k
            for k, v in plan.items()
            if (v["expected"] == "reach") == (phase != "miss")
        }
        seen = set()
        for key, r in rows.items():
            k, gap = key.rsplit("-", 1)
            require(
                k not in seen
                and int(gap) == int(phase == "short")
                and r["model"] == meta[k]["model"],
                "identity",
            )
            seen.add(k)
            x = plan[k]
            limit = 600 if phase == "miss" else 900
            require(r["bound"] == x["n"] + 5 - int(gap) and r["limit"] == limit, "bound")
            require(
                r["log"] == digest(d / phase / key / "result.log")
                and r["commands"] == digest(d / phase / key / "commands"),
                "log",
            )
            counts[r["answer"]] += 1
            lengths[f"{x['n']}/{r['answer']}"] += 1
            total += r["elapsed_ms"]
            peak = max(peak, r["rss_bytes"])
            if r["answer"] == "timeout":
                missing.append(k)
        require(seen == required, "coverage")
        sizes[phase] = dict(
            counts=counts,
            by_length=lengths,
            peak=peak,
            summed_ms=round(total, 2),
            timeouts=sorted(missing),
            digest=digest(file),
        )
        print(phase, counts, peak)
    emit(d / "summary.json", sizes)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
