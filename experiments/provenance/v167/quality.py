"""Recount the published sampling metadata. No compilation or reachability queries."""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v155"))
from packet import PINS, locked
from reference155 import check, record
from review import review


def aggregate(items):
    counts = Counter(x[0] for x in items)
    producers = {(repo, rev, p) for repo, rev, p, _ in items}
    readers = {(repo, rev, c) for repo, rev, _, c in items}
    return {
        "pairs": len(items),
        "projects": len(counts),
        "revision_pairs": len({(n, v) for n, v, _, _ in items}),
        "sender_files": len(producers),
        "receiver_files": len(readers),
        "distinct_root_files": len(producers | readers),
        "files_in_both_roles": len(producers & readers),
        "per_project": sorted(counts.values(), reverse=True),
        "extra_sender_occurrences": len(items) - len(producers),
        "extra_receiver_occurrences": len(items) - len(readers),
    }


def audit(root):
    packet = root / "provenance-v155/ballots"
    votes = review(packet, packet / "blank-A.csv", packet / "blank-B.csv")
    check(set(votes.values()) == {"pending"}, "expected original blank templates")
    data = json.loads((packet / "private-index.json").read_bytes())
    previous = json.loads((V / "v155/results.json").read_bytes())["cohort"]
    registry = {
        k: json.loads(locked(root / "provenance-v153/paired" / k / "index.json", h))
        for k, h in PINS.items()
    }
    seen = set()
    files = {}
    groups = defaultdict(list)
    for row in data.values():
        repo, rev = row["repository"], row["revision"]
        group, index = row["group"], row["index"]
        ref = registry[group][index]
        check((group, index) not in seen, "duplicate")
        seen.add((group, index))
        first, second = row["ordered"]
        check(
            [row["files"][name] for name in row["ordered"]]
            == [ref["source"], ref["reader"]],
            "source and destination ordering",
        )
        for name, h in row["files"].items():
            check(files.setdefault((repo, rev, name), h) == h, "mixed revision")
        item = (repo, rev, first, second)
        groups[group].append(item)
        groups["all"].append(item)
        if ref["pull_request"] and (ref["artifact"] or ref["cache"]):
            groups["direct"].append(item)
            if ref["artifact"]:
                groups["artifact"].append(item)
            if ref["cache"]:
                groups["cache"].append(item)
    check(
        seen == {(k, i) for k in registry for i in range(len(registry[k]))},
        "index coverage",
    )
    out = {k: aggregate(v) for k, v in groups.items()}
    check(
        len(files) == previous["files"]
        and len(set(files.values())) == previous["contents"],
        "files",
    )
    check(
        len(set(groups["all"])) == len(data)
        and out["all"]["projects"] == previous["projects"],
        "duplicates",
    )
    check(out["direct"]["pairs"] == sum(previous["direct"].values()), "direct")
    return {
        "cohorts": out,
        "all_files": len(files),
        "support_only": len(files) - out["all"]["distinct_root_files"],
        "templates": dict(Counter(votes.values())),
        "precision": None,
        "recall": None,
    }


if __name__ == "__main__":
    result = audit(Path(sys.argv[1]))
    if len(sys.argv) > 2:
        record(Path(sys.argv[2]), result)
    else:
        check(
            result == json.loads((Path(__file__).parent / "results.json").read_bytes()),
            "recount",
        )
    print(result)
