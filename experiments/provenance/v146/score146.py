from pathlib import Path
import sys, statistics
from collections import Counter
from replay146 import require, read, digest, emit, WRITE


def metrics(entries):
    usable = [r for r in entries if r["status"] == "verified"]

    def stats(values):
        return dict(
            min=round(min(values), 3),
            median=round(statistics.median(values), 3),
            max=round(max(values), 3),
        )

    group = dict(
        n=len(entries),
        states=Counter(r["status"] for r in entries),
        verified_write=sum(r["goal"] == WRITE for r in usable),
        negative_rejected=len(usable),
    )
    if usable:
        group.update(
            depth=stats([r["steps"] for r in usable]),
            ratio=stats([r["projected"] / r["all_values"] for r in usable]),
            elapsed_s=stats(
                [
                    sum(r["runs"][k]["ms"] for k in ("search", "complete", "replay"))
                    / 1000
                    for r in usable
                ]
            ),
            peak_MiB={
                k: round(max(r["runs"][k]["rss"] for r in usable) / (1 << 20), 2)
                for k in ("search", "complete", "replay")
            },
        )
    return group


def main(s):
    p = s / "panel/rows.json"
    rows = read(p)
    two = [r for k, r in rows.items() if not k.startswith("c")]
    four = [r for k, r in rows.items() if k.startswith("c")]
    require(len(two) == 12 and len(four) == 24, "groups")
    valid = {k: r for k, r in rows.items() if r["status"] == "verified"}
    for k, r in valid.items():
        require(r["steps"] == r["witness"]["received"] > r["witness"]["saved"] > 0, k)
        require(
            r["projected"] <= r["all_values"]
            and r["partial"] != r["full"] != r["negative"],
            k,
        )
        require(r["witness"]["permission"] == (r["goal"] == WRITE), k)
    values = dict(
        groups=dict(two=metrics(two), four=metrics(four)),
        rows=digest(p),
        unknown={k: r["status"] for k, r in rows.items() if k not in valid},
    )
    print(values)
    emit(s / "summary.json", values)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
