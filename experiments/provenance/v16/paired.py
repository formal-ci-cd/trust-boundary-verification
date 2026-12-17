"""Exact paired comparison. Only the extra TRANS conjuncts may change the dynamics."""

import json
import sys
from collections import Counter
from pathlib import Path

from scan import digest, require, summarize, write


def get(path):
    return json.loads(path.read_bytes())


def index(path):
    rows = get(path / "records.json")
    result = {r["key"]: r for r in rows}
    require(len(result) == len(rows) == 1000, "row identities")
    return result


def pair(d):
    orig, off, watch, strict = [
        index(d / p) for p in ("orig", "off", "watch", "strict")
    ]
    require(orig.keys() == off.keys() == watch.keys() == strict.keys(), "keys")
    counts = Counter()
    units = []
    for key, a in orig.items():
        b, c, e = off[key], watch[key], strict[key]
        require(
            all(
                z["source"] == a["source"] and z["exit"] == a["exit"] for z in (b, c, e)
            ),
            key,
        )
        if a["exit"]:
            counts["rejected"] += 1
            continue
        require(a["flat"] and c["flat"] and e["flat"], "flatten " + key)
        for z in (b, c, e):
            for k in ("named", "material", "layouts", "objects", "media"):
                require(z[k] == a[k], f"{key}: {k}")
        for k in ("model", "mapping"):
            require(a[k] == b[k], "default regression " + key)
        counts["same_default"] += 1
        if not e["upload_count"]:
            require(c["model"] == e["model"] == a["model"], key)
            counts["no_upload"] += 1
        else:
            rows = get(d / "strict" / key / "model.smv.map.json")["upload_presence"]
            constraints = {
                f"TRANS actor = {r['job'] + 1} -> !{r['empty']}"
                for r in rows
                if r["assumed"]
            }
            require(
                len(constraints) == sum(r["assumed"] for r in rows), "duplicate " + key
            )
            lines = []
            for label, z in [("orig", a), ("watch", c), ("strict", e)]:
                p = d / label / key / "model.smv"
                require(digest(p) == z["model"], "model " + key)
                lines.append(p.read_text().splitlines())
            ref, monitor, new = lines
            require(
                [s for s in new if s not in constraints] == monitor
                and len(new) == len(monitor) + len(constraints),
                "TRANS " + key,
            )
            symbols = {
                r[k]
                for r in rows
                for k in ("available", "empty", "attempted", "unresolved")
            }
            symbols.update(f"upload_j{r['job']}_s{r['step']}_resolved" for r in rows)
            projected = [
                s
                for s in monitor
                if not (
                    s.startswith("  upload_j")
                    and s.split()[0] in symbols
                    or s.startswith("CTLSPEC NAME no_upload_j")
                    and s.split()[2][3:] in symbols
                )
            ]
            if "DEFINE" not in ref:
                projected.remove("DEFINE")
            require(projected == ref, "observer " + key)
            require(
                all(r["assumed"] == bool(r["objects"]) for r in rows), "assumption gate"
            )
            counts["unresolved_sites"] += len(rows) - len(constraints)
            counts["only_constraint_added" if constraints else "no_resolved_name"] += 1
            counts["sites"] += len(constraints)
        if a["media"]:
            units.append(
                {
                    "key": key,
                    "media": a["media"],
                    "paths": a["layouts"],
                    "material": a["material"],
                    "upload_sites": e["upload_count"],
                }
            )
    report = {
        "checks": counts,
        "total": summarize(list(strict.values())),
        "receipt_cohort": units,
    }
    print(counts)
    return report


if __name__ == "__main__":
    write(Path(sys.argv[2]), pair(Path(sys.argv[1])))
