"""Compare the same formulations and directional changes, preserving the unit of observation."""

import json
import sys
from collections import Counter
from pathlib import Path

from design import sha, write
from run import PIN, read, require


def compare(root, dest):
    plan = read(root / "summary.json")
    results = read(root / "rows.json")
    require(plan["plan"] == PIN and len(results) == plan["count"] == 4096, "volume")
    labels = ["base", "off", "rename", "reverse"]
    keys = [f"{i:010b}" for i in range(1024)]
    pairs = Counter()
    positive = Counter()
    identical = Counter()
    changes = {}
    for label in labels:
        require(
            all(not item["mismatches"] for item in plan["variants"][label].values()),
            "disagreement",
        )

    def evidence(k, v="base"):
        row = results[v + "/" + k]
        require(
            row["status"] == "answered"
            and row["sat"]["answers"] == row["backward"]["answers"],
            "both",
        )
        ans = row["sat"]["answers"]
        require(
            len(ans) == 12 and set(ans.values()) <= {"reach", "unreachable"}, "verdict"
        )
        return {q for q, value in ans.items() if value == "reach"}

    for k in keys:
        yes, off = evidence(k), evidence(k, "off")
        require(yes == evidence(k, "rename") == evidence(k, "reverse"), "metamorphic")
        require(off <= yes, "disabled")
        for v in labels[1:]:
            identical[v] += (
                results["base/" + k]["model"] == results[v + "/" + k]["model"]
            )
        group = "cache" if k[0] == "1" else "artifact"
        source = "explicit" if k[8] == "0" else "opaque"
        if "l2" in yes:
            positive[group + "/" + source] += 1
            require(("l2" in off) == (source == "explicit"), "classification")
        if "l2" in yes:
            require(len({"l2_done", "l2_failed"} & yes) == 1, "terminal")
        pairs[
            "both" if "l2" in off else "conditional" if "l2" in yes else "absent"
        ] += 1
    for i, name in enumerate(
        [
            "cache",
            "save",
            "receive",
            "read",
            "pr",
            "write",
            "replace",
            "needs",
            "indirect",
            "fail",
        ]
    ):
        counts = Counter()
        for k in keys:
            if k[i] == "1":
                continue
            other = k[:i] + "1" + k[i + 1 :]
            a = evidence(k)
            b = evidence(other)
            for q in a ^ b:
                counts[q + ("/gain" if q in b else "/loss")] += 1
        changes[name] = counts
    report = dict(
        plan=PIN,
        aggregate=sha(root / "summary.json"),
        models=len({v["model"] for v in results.values()}),
        model_byte_equal_to_base=identical,
        positive=positive,
        access=pairs,
        edges=changes,
    )
    if not dest.exists():
        write(dest, report)
    require(read(dest) == report, "aggregate")
    print(sha(dest), report["models"], dict(identical), dict(pairs))


if __name__ == "__main__":
    compare(*map(Path, sys.argv[1:]))
