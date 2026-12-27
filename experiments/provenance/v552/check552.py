"""Recount the final structural profiles with every input and assumption arm kept separate."""

import sys
from collections import Counter
from pathlib import Path

from replay552 import D, V, check, pairs

sys.path.insert(0, str(V / "v549"))
from check549 import replay


def audit(doc):
    dev = pairs.read(V / "v541/results.json")
    post = pairs.read(V / "v548/results.json")
    extra = pairs.read(V / "v549/sensitivity.json")
    check(
        doc["before"] == post["compiler"] and len(bytes.fromhex(doc["after"])) == 32,
        "version",
    )
    for mode, old, goal in [
        ("fixed", [dev["development"], post["evaluation"]], (75, 215)),
        ("supplement", [dev["supplemented"], post["support_effect"]], (80, 218)),
        ("assumptions", [extra["development"], extra["evaluation"]], (81, 220)),
    ]:
        for i, group in enumerate(["development", "evaluation"]):
            row = doc[mode][group]
            check(
                row["before"] == old[i]["after"] and row["count"] == (100, 302)[i],
                "same group",
            )
            for j, label in enumerate(("before", "after")):
                counts = Counter()
                for transition, n in row["matrix"].items():
                    check(
                        type(n) is int and n > 0 and len(transition.split("/")) == 2,
                        "count",
                    )
                    counts[transition.split("/")[j]] += n
                v = row[label]
                check(
                    counts == v["groups"] and sum(counts.values()) == row["count"],
                    "partition",
                )
                check(
                    v["flat"]
                    == v["generated"]
                    == sum(counts[x] for x in ("both", "neither", "save", "receive"))
                    and v["both"] == counts["both"],
                    "role counts",
                )
                check(
                    0 <= v["both_with_region"] <= v["both"]
                    and 0 <= v["both_with_unsupported_role"] <= v["both"],
                    "subsets",
                )
            check(
                row["matrix"]["both/both"] == row["before"]["both"]
                and row["both_loss"] == 0
                and row["after"]["both"] == goal[i]
                and row["both_gain"] == goal[i] - row["before"]["both"],
                "change",
            )
        print(mode, goal)


def local(w, old, doc):
    replay(w, doc["after"])
    a = pairs.read(w / "new550/results.json")
    b = pairs.read(V / "v550/results.json")
    check(
        a["compiler"] == doc["after"] and {**b, "compiler": a["compiler"]} == a,
        "same run",
    )
    check(
        pairs.read(w / "roots-result.json") == pairs.read(old / "roots-result.json"),
        "general counts",
    )
    a, b = [pairs.read(d / "roots/results.json") for d in (w, old)]
    check(len(a) == 1000 and a.keys() == b.keys(), "general roster")
    for k in a:
        check(a[k].keys() == b[k].keys(), "arms")
        for arm, x in a[k].items():
            y = b[k][arm]
            check(
                x["status"] == y["status"] and x.get("model") == y.get("model"),
                "general replay",
            )
    check(doc == pairs.read(w / "trials/profiles.json"), "published profiles")


if __name__ == "__main__":
    data = pairs.read(D / "profiles.json")
    audit(data)
    if len(sys.argv) > 1:
        local(Path(sys.argv[1]), Path(sys.argv[2]), data)
