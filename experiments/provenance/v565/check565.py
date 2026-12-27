"""Check the archived Action fingerprints and partition every initially missing case."""

import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

from compare565 import D, V, encode, need, read


def verify(originals=None):
    before = read(V / "v563/label-counts.json")
    d = read(D / "comparison.json")
    extra = read(D / "identity.json")
    old = read(V / "v551/evidence.json")
    registry = read(V.parents[1] / "assets/artifact-variants-initial.json")
    need(len(registry) == 2, "registry")
    for role, row in zip(("upload", "download"), registry, strict=True):
        ref = f"actions/{role}-artifact@v4.0.0"
        prior = old[ref]
        features = ["initial-v4-named"]
        if role == "upload":
            features += [
                "implicit-hidden-files",
                "absent-artifact-digest",
                "absent-artifact-url",
            ]
        need(
            row
            == {
                "reference": ref,
                "revision": prior["revision"],
                "features": features,
                "metadata_sha256": prior["hashes"]["action.yml"],
            },
            "tag identity",
        )
        if originals is not None:
            for n, sha in prior["hashes"].items():
                need(
                    sha256(
                        (originals / prior["revision"][:7] / n).read_bytes()
                    ).hexdigest()
                    == sha,
                    "pinned source",
                )
    need(
        d["roots"]["flat"] == 971
        and d["root_model_changes"] == d["root_status_changes"] == 0,
        "roots",
    )
    release = d["fixed"]["after"]["compiler"]
    for arm, count, roles in [
        ("fixed", 137, 216),
        ("supplement", 137, 219),
        ("assumptions", 140, 221),
    ]:
        rec = d[arm]
        old_roles = read(V / "v560/comparison.json")[arm]
        for group in ("development", "evaluation"):
            a = rec["role_change"][group]
            need(
                encode(a["before"]) == encode(old_roles[group]["after"])
                and a["both_loss"] == 0
                and a["both_gain"] == int(group == "evaluation"),
                "change",
            )
            need(
                a["after"]["both"]
                == (roles if group == "evaluation" else a["before"]["both"]),
                "positions",
            )
        cases = d["remaining"][arm]
        totals = Counter()
        for t, n in cases.items():
            kind, reason, after = t.split("/")
            totals[kind] += n
            if after == "represented":
                need(
                    kind == "overlap"
                    and (
                        reason == "initial_v4"
                        or (arm == "assumptions" and reason == "path")
                    ),
                    "reason",
                )
                totals["new"] += n
        need(
            totals == {"disjoint": 7, "overlap": 40, "new": count - 136}, "47 controls"
        )
        versions = [(rec["after"], count)]
        if arm in extra:
            need(
                extra[arm]["evaluation"]["after"]["both"] == roles + 1
                and extra[arm]["evaluation"]["both_loss"] == 0
                and extra[arm]["evaluation"]["after"]["flat"]
                == rec["role_change"]["evaluation"]["after"]["flat"] + 1,
                "archive context",
            )
            versions.append((extra[arm]["matched"], count + 1))
        for row, n in versions:
            need(
                row["compiler"] == release and row["labels"] == before["digest"],
                "registration",
            )
            for g in ["development", "evaluation"]:
                test = row[g]
                m = test["pairs"]
                ref = before[g]
                need(
                    test["full_name_match"]
                    == m["disjoint/disjoint"] + m["overlap/overlap"]
                    == (n if g == "evaluation" else 41),
                    "matches",
                )
                for x in ("disjoint", "overlap"):
                    need(
                        sum(
                            m.get(x + "/" + y, 0)
                            for y in [x, "rejected", "unrepresented"]
                        )
                        == ref["pairs"][x],
                        "all labels",
                    )
                for p, q in zip(test["positions"], ref["positions"], strict=True):
                    need(
                        set(p) <= {"correct", "rejected", "unrepresented"}
                        and sum(p.values()) == q["static"],
                        "sites",
                    )
    print(
        "47 outcomes accounted for; literal names 137/183, 140/183, 141/183 with archived repository"
    )


if __name__ == "__main__":
    verify(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
