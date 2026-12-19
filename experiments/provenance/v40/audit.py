"""Recount using operation kinds and object coordinates. Keep site data offline."""

import sys
from collections import Counter
from pathlib import Path

from tally import DIRECT, GROUPS, MERGE, RESTORE, SAVE, V, digest, lines, read, require

PINS = {
    "dev": "50e700b90e5c66f7d5e912f58156805d7e8706da01996ae312021683ee647eea",
    "confirm": "765255572895568bf79fe5834bc39d6a8d9dea98ee5e34b4f67fb24c1f9a9939",
}


def check_position(s, m):
    if m is None:
        return "rejected"
    a = s["action"]
    flags = []
    for ji, j in enumerate(m["ir"]["jobs"]):
        for ti, t in enumerate(j["steps"]):
            if t["source"].removeprefix("./") != "input.yml:" + s["src"]:
                continue
            ops = t["operations"]
            pool = [o for o in m["objects"] if o["job"] == ji and o["step"] == ti]
            if a in ("upload-artifact", MERGE):
                ok = any(
                    x["kind"] == ("Upload" if a != MERGE else "MergeArtifacts")
                    for x in ops
                ) and any(not o["cache"] for o in pool)
            elif a == "download-artifact":
                ok = any(x["kind"] == "Download" for x in ops)
            else:
                ok = any(
                    x["kind"] == "Cache"
                    and (a not in RESTORE or x["restore"])
                    and (a not in SAVE or x["save"])
                    for x in ops
                )
                if a in SAVE:
                    ok = ok and any(o["cache"] for o in pool)
            flags.append(ok)
    return (
        "unlinked"
        if not flags
        else "all"
        if all(flags)
        else "partial"
        if any(flags)
        else "none"
    )


def main(root, out):
    rows = read(root / "table/local.json")
    summary = read(root / "table/summary.json")
    current = read(root / "base/records.json")
    old = read(Path("outputs/provenance-v18/base/records.json"))
    require(len(rows) == 1000 and current == old, "current vs v18")
    raw = read(root / "base/summary.json")["total"]
    require(raw["compiled"] == raw["flat"] == 934 and raw["receive"] == 92, "base")
    delta = Counter()
    changed = set()
    tags = Counter()
    count = 0
    alias = read(V / "v6/aliases.json")
    for tag in GROUPS:
        previous = Path("outputs/provenance-v6/bench") / tag / "reports.jsonl"
        require(digest(previous) == PINS[tag], "old reports")
        group = [r for r in rows if r["key"].startswith(tag + "-")]
        for r, oldrow in zip(group, lines(previous), strict=True):
            require(r["sha"] == oldrow["input"], "source")
            m = (
                None
                if r["error"]
                else read(root / "base" / r["key"] / "model.smv.map.json")
            )
            for s in r["sites"]:
                if s["action"] in DIRECT:
                    require(check_position(s, m) == s["grade"], "operation")
                    tags[s["grade"]] += 1
            direct = [s for s in r["sites"] if not s["via"]]
            for s, b in zip(direct, oldrow["scan"]["sites"], strict=True):
                require(all(s[k] == b[k] for k in ("src", "ref", "line")), "pair")
                for role, pool, field in [
                    ("save", SAVE, "status"),
                    ("restore", RESTORE, "lookup"),
                ]:
                    if s["action"] not in pool:
                        continue
                    before = b.get(field, "rejected")
                    after = s.get(field, "rejected")
                    count += 1
                    if before != after:
                        delta[
                            "/".join(
                                [role, s["action"], before, after, ",".join(b["diag"])]
                            )
                        ] += 1
                        changed.add(r["key"])
        for role in ["save", "restore"]:
            require(
                sum(alias[tag][role].values())
                == sum(summary[tag]["roles"][role]["total"].values()),
                "previous denominators",
            )
    require(tags == summary["total"]["all"]["grades"], "totals")
    after = summary["total"]["roles"]
    before = {k: sum(alias[t][k]["all"] for t in GROUPS) for k in ("save", "restore")}
    require(
        sum(after["save"]["direct"].values()) + sum(after["restore"]["direct"].values())
        == count,
        "roles",
    )
    result = {
        "same_v18_records": len(rows),
        "v6_pins": PINS,
        "operation_check": tags,
        "v6_including_aliases": before,
        "v6_direct_transitions": delta,
        "direct_roles": count,
        "changed_files": len(changed),
    }
    with out.open("x") as f:
        import json

        json.dump(result, f, sort_keys=True, indent=2)
        f.write("\n")
    print(result)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
