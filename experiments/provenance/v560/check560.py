"""Compare the same inputs by role and generated structure. Never export project-level data."""

import gzip
import json
import sys
from collections import Counter
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v552"))
from check552 import audit, check, pairs, replay
from replay552 import diff

ARMS = ["fixed", "supplement", "assumptions"]
GROUPS = ["development", "evaluation"]


def same(a, b, name):
    check(json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True), name)


def changed(rows, fields):
    out = Counter()
    for a, b in rows:
        check(
            all(a.get(k) == b.get(k) for k in (a.keys() | b.keys()) - fields),
            "out of scope change",
        )
        for k in fields:
            if a.get(k) != b.get(k):
                out[k] += 1
    return dict(out)


def collect(old, new):
    roots = pairs.read(new / "roots-result.json")
    same(roots, pairs.read(old / "roots-result.json"), "root counts")
    ra, rb = [pairs.read(w / "roots/results.json") for w in [old, new]]
    check(
        ra.keys() == rb.keys()
        and len(ra) == 1000
        and all(ra[k].keys() == rb[k].keys() for k in ra),
        "roster",
    )
    root_delta = changed(
        ((ra[k][arm], rb[k][arm]) for k in ra for arm in ra[k]), {"model", "mapping"}
    )
    stats = {
        "roots": roots,
        "root_change_by_arm": root_delta,
        "root_arms": sum(map(len, ra.values())),
        "unique_model_changes": sum(
            any(ra[k][a].get("model") != rb[k][a].get("model") for a in ra[k])
            for k in ra
        ),
    }
    before = pairs.read(old / "trials/profiles.json")
    after = pairs.read(new / "trials/profiles.json")
    same(before, pairs.read(V / "v552/profiles.json"), "old release")
    stats.update(before=before["after"], after=after["after"])
    for arm in ARMS:
        a, b = [pairs.read(w / f"trials/{arm}-private.json") for w in [old, new]]
        check(len(a) == len(b) == 402, "total")
        stats[arm] = {}
        for key, s in zip(GROUPS, [slice(None, 100), slice(100, None)], strict=True):
            x = diff(a[s], b[s])
            for doc, k in [(before, "before"), (after, "after")]:
                same(x[k], doc[arm][key]["after"], key)
            x["changed"] = changed(
                zip(a[s], b[s], strict=True), {"model", "diagnostics", "members"}
            )
            x["witness_unresolved"] = sum(
                "artifact-region-witness-unresolved" in r.get("diagnostics", [])
                for r in b[s]
            )
            stats[arm][key] = x
    return stats


def confirm(new):
    doc = pairs.read(D / "comparison.json")
    binary = doc["after"]
    replay(new, binary)
    for f, g in [
        ("new550/results.json", "v550/results.json"),
        ("check554/result.json", "v554/result.json.gz"),
        ("final556/results.json", "v556/results.json"),
        ("final556/before.json", "v556/before.json"),
        ("final557/result.json", "v557/result.json"),
        ("full558/checks.json", "v558/checks.json"),
        ("trial3/model.json", "v559/model.json"),
    ]:
        actual = pairs.read(new / f)
        expected = (
            json.loads(gzip.decompress((V / g).read_bytes()))
            if g.endswith(".gz")
            else pairs.read(V / g)
        )
        same(actual, {**expected, "compiler": binary}, g)
    print(
        "All release replays, including the 54 scale trials, agree after separating timing and compiler identity."
    )


def main():
    x = pairs.read(D / "comparison.json")
    ref = pairs.read(V / "v552/profiles.json")
    check(
        x["before"] == ref["after"]
        and x["after"] == pairs.read(V / "v559/model.json")["compiler"],
        "builds",
    )
    audit(ref)
    same(
        x["after"],
        pairs.read(V / "v558/checks.json")["compiler"],
        "final generator checks",
    )
    cases = {"fixed": (59, 155), "supplement": (64, 158), "assumptions": (65, 162)}
    for arm in ARMS:
        for group in GROUPS:
            r = x[arm][group]
            same(r["before"], ref[arm][group]["after"], "previous")
            g = GROUPS.index(group)
            same(
                r["after"], {**r["before"], "both_with_region": cases[arm][g]}, "counts"
            )
            same(
                r["changed"],
                [
                    {"diagnostics": 1, "model": 2},
                    {"diagnostics": 2, "members": 2, "model": 11},
                ][g],
                "changed fields",
            )
            same(
                r["matrix"],
                {k + "/" + k: n for k, n in r["before"]["groups"].items()},
                "role matrix",
            )
            same(r["count"], [100, 302][g], "group size")
            check(
                r["before"]["groups"] == r["after"]["groups"]
                and r["both_loss"] == r["both_gain"] == 0
                and all(len(set(k.split("/"))) == 1 for k in r["matrix"]),
                "role reversals",
            )
            check(
                r["witness_unresolved"] == 0
                and r["after"]["flat"] - r["same_smv"] == r["changed"]["model"],
                "model totals",
            )
    check(
        x["roots"]["sample"] == 1000
        and x["roots"]["flat"] == 971
        and x["root_arms"] == 1080
        and x["unique_model_changes"] == 6
        and x["root_change_by_arm"] == {"mapping": 43, "model": 6},
        "general",
    )
    if len(sys.argv) > 1:
        old, new = map(Path, sys.argv[1:])
        same(x, collect(old, new), "local structures")
        confirm(new)
    print(
        "v560: 1000 roots, 402 pairs in three arms. Model digests can change without a role change."
    )


if __name__ == "__main__":
    main()
