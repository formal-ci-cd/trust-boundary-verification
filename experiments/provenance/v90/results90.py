"""Paired comparisons with both orderings and an explicit completion denominator."""

from matched import read, emit, require, digest, PIN, sha
from statistics import median, mean
from pathlib import Path
from collections import Counter
import sys


def main(src, d):
    plan = read(src / "plan.json")
    require(digest(src / "plan.json") == PIN, "inputs")
    order = read(d / "main/plan.json")
    rows = read(d / "main/rows.json")
    require(
        order
        == {
            k: ("ABBA" if i % 2 == 0 else "BAAB")
            for i, k in enumerate(sorted(plan, key=lambda k: sha(k.encode())))
        }
        and rows.keys() == plan.keys(),
        "keys",
    )
    prev = {m: read(src / m / "rows.json") for m in ("combined", "bdd")}
    complete = {}
    verdict = Counter()
    for k, r in rows.items():
        label = plan[k]["expect"]
        require(
            len(r) == 4
            and "".join({"combined": "A", "bdd": "B"}[e["method"]] for e in r)
            == order[k],
            "order",
        )
        for x in r:
            require(
                prev[x["method"]][k]["answer"] == label
                and x["answer"] in ("unknown", label)
                and x["ms_total"] > 0,
                "prior",
            )
            verdict[x["method"] + "/" + x["answer"]] += 1
        if any(x["answer"] == "unknown" for x in r):
            continue
        complete[k] = {
            m: [x["ms_total"] / 1000 for x in r if x["method"] == m] for m in prev
        }

    def stats(keys):
        totals = {m: [mean(complete[k][m]) for k in keys] for m in prev}
        faster = [
            tuple(
                a < b
                for a, b in zip(
                    complete[k]["combined"], complete[k]["bdd"], strict=True
                )
            )
            for k in keys
        ]
        return dict(
            n=len(keys),
            both_faster=sum(all(e) for e in faster),
            first_faster=sum(e[0] for e in faster),
            second_faster=sum(e[1] for e in faster),
            avg_faster=sum(
                a < b for a, b in zip(totals["combined"], totals["bdd"], strict=True)
            ),
            timing_s={
                m: dict(
                    median=round(median(l), 3),
                    sum=round(sum(l), 3),
                    max=round(max(l), 3),
                )
                for m, l in totals.items()
                if l
            },
        )

    groups = {"all": stats(list(complete))}
    for label in ("reach", "unreachable"):
        groups[label] = stats([k for k in complete if plan[k]["expect"] == label])
    for seq in ("ABBA", "BAAB"):
        groups[seq] = stats([k for k in complete if order[k] == seq])
    emit(
        d / "summary.json",
        dict(
            inputs=len(plan),
            order=digest(d / "main/plan.json"),
            rows=digest(d / "main/rows.json"),
            outcomes=verdict,
            groups=groups,
        ),
    )
    print(verdict, groups["all"])


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
