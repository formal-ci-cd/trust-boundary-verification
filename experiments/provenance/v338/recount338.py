"""Combine the disjoint groups, and report paired checks with their denominators."""

import sys
from collections import Counter
from pathlib import Path
from statistics import median

from trial338 import check, design, dump, read, require

if __name__ == "__main__":
    if len(sys.argv) == 4:
        pilot, rest, dest = (Path(x) for x in sys.argv[1:])
        data = read(pilot.read_bytes())
        remaining = read(rest.read_bytes())
        check(data, "pilot")
        check(remaining, "rest")
        require(data["rows"].keys().isdisjoint(remaining["rows"]), "duplicates")
        data["rows"].update(remaining["rows"])
        check(data, "combined")
        dump(dest, data)
    else:
        data = read(Path(__file__).with_name("results.json").read_bytes())
    check(data, "combined")
    _, cases, _ = design()
    freq = Counter()
    measured = []
    for k, r in data["rows"].items():
        if "refused" in r:
            continue
        require(
            len(r["positions"]) == r["helpers"]
            and r["before"] == 67 + 16 * r["helpers"]
            and r["after"] == 25,
            "profile",
        )
        for m in ("full", "compact"):
            rec = r[m]
            require(
                all(type(x) is int and x in (0, 1) for x in rec["answers"].values())
                and rec["elapsed_ms"] > 0
                and rec["rss_bytes"] > 0
                and len(rec["log"]) == 64,
                "metrics",
            )
        answers = r["full"]["answers"]
        require(answers == r["compact"]["answers"], "matched")
        possible = answers["no_pr_artifact_boundary"]
        yes = answers["no_boundary_outcome_saved_yes"]
        no = answers["no_boundary_outcome_saved_no"]
        branch = answers["no_boundary_outcome_saved_branch"]
        require(
            possible == yes and (yes or no) and (not branch or (yes and no)),
            "terminal correspondence",
        )
        label = (
            "branch" if branch else "mix" if yes and no else "all" if yes else "none"
        )
        require(label == cases[k]["class"], k)
        freq[label] += 1
        measured.append(r)
    require(freq == {"branch": 42, "all": 42, "none": 42, "mix": 14}, "classes")
    print("settings", freq)
    for m in ("full", "compact"):
        seen = {}
        for r in measured:
            v = r[m]
            require(
                seen.setdefault(v["model"], v["answers"]) == v["answers"],
                "inconsistent repeat",
            )
        print(
            m,
            "distinct",
            len(seen),
            "median ms",
            round(median(r[m]["elapsed_ms"] for r in measured), 3),
        )
