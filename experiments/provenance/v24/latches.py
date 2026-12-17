"""Prove missing reads by strengthening with every per-site read latch and live tag."""

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v18"))
import assess
import named
import recipes
from cohort import read, require, write
from strengthen import either


def main(a):
    plan = read(a.input / "plan.json")
    rows = read(a.earlier / "records.json")
    require(set(plan) == set(rows) and len(rows) == 21, "cohort")
    if not a.audit:
        a.dest.mkdir()
    count = 0
    changes = Counter()
    for k, r in rows.items():
        prev = r["type_only"]
        if "unknown" in prev.values():
            count += 1
            src = a.input / "typed" / k
            m = read(src / "model.smv.map.json")
            q = named.questions(plan[k], m)
            flags = [
                s[name]
                for s in m["received_reads"]["opaque"]
                for name in ["member_read", "member_not_read"]
            ]
            tags = list(m["lineage"]["states"].values())
            require(
                tags and flags and set(flags + tags) <= m["variables"].keys(),
                "empty helper",
            )
            terms = {
                "initial": "TRUE",
                "including_history": either([q["choice"], q["decline"], *flags, *tags]),
            }
            d = a.dest / k
            if not a.audit:
                d.mkdir()
                row = named.check(d, src / "model.smv", terms, "sat", 6, 300)
                write(d / "row.json", row)
            recipes.parse((d / "commands").read_text(), terms.keys(), 6, False)
            result = assess.verify_direct(d, src / "model.smv", terms, True)
            if result["including_history"] == "unreachable":
                for name in ["choice", "decline"]:
                    require(prev[name] != "reach", "conflict")
                    prev[name] = "unreachable"
        for item, x in prev.items():
            changes[item + "_" + x + "_" + r["both"][item]] += 1
    summary = {"cases": len(rows), "retries": count, "changes": dict(changes)}
    if not a.audit:
        write(a.dest / "records.json", rows)
        write(a.dest / "summary.json", summary)
    require(
        rows == read(a.dest / "records.json")
        and summary == read(a.dest / "summary.json"),
        "drift",
    )
    print(summary)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for name in ("input", "earlier", "dest"):
        p.add_argument(name, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
