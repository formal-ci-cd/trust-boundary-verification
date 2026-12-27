"""Check published counts and, with local records, classify operation visibility without querying routes."""

import re
import sys
from collections import Counter
from pathlib import Path

from archive538 import check, pairs, save

D = Path(__file__).resolve().parent


def local(root):
    units = pairs.read(root / "private.json")
    check(
        len({tuple(u["inputs"]) for u in units}) == len(units) == 100, "deduplication"
    )
    counts = Counter()
    support = 0
    failure = Counter()
    ops = Counter()
    coverage = Counter()
    for i, u in enumerate(units):
        support += len(u["support"]) - 2
        p = root / f"{i:03d}-coedit"
        check(
            all(pairs.sha(p / Path(n).name) == h for n, h in u["support"].items()),
            "local support",
        )
        r = u["results"][1]
        if r["status"] == "rejected":
            msg = (p / "compile.log").read_text()
            label = r["reason"]
            if label == "other":
                keys = {
                    "外部再利用": "external",
                    "runまたはuses": "step_kind",
                    "の上限を超えました": "limit",
                    "未定義": "undefined",
                }
                label = next((n for s, n in keys.items() if s in msg), label)
            failure[label] += 1
            continue
        m = pairs.read(p / "model.smv.map.json")
        tags = {x["code"] for x in m["ir"]["diagnostics"]}
        counts.update(tags)
        observed = [
            (j["run"], op)
            for j in m["ir"]["jobs"]
            for step in j["steps"]
            for op in step["operations"]
        ]
        flags = []
        for run, kind, prefix in [
            (0, "Upload", "actions/upload-artifact@"),
            (1, "Download", "actions/download-artifact@"),
        ]:
            present = any(n == run and op["kind"] == kind for n, op in observed)
            flags.append(kind if present else "absent")
            if not present:
                lost = {
                    op["action"].lower().removeprefix(prefix)
                    for n, op in observed
                    if n == run
                    and op["kind"] == "Unsupported"
                    and op["action"].lower().startswith(prefix)
                }
                check(lost, "unexplained role")
                category = {
                    (
                        "sha"
                        if re.fullmatch("[a-f0-9]{40}", v)
                        else "other"
                        if not re.fullmatch("v[0-9]+", v)
                        else v
                    )
                    for v in lost
                }
                ops[kind + "/" + ",".join(sorted(category))] += 1
        coverage["/".join(flags) + "/" + r["status"]] += 1
    return {
        "principal_texts": len({h for u in units for h in u["inputs"]}),
        "extra_occurrences": support,
        "rejected": dict(failure),
        "operations": dict(coverage),
        "unrepresented_role": dict(ops),
        "diagnostic_pairs": dict(counts),
    }


def verify(summary, shared, roles):
    s = summary["join"]
    check(
        s["references"]
        == sum(s[k] for k in ("not_in_bundle", "ambiguous", "joined", "self"))
        == 9923,
        "join count",
    )
    check(
        s["joined"]
        >= s["direct"]
        >= s["distinct_contents"]
        >= s["projects"]
        >= s["deduplicated"]
        >= s["selected"]
        == 100,
        "selection",
    )
    check(
        summary["compiler"]
        == shared["compiler"]
        == pairs.read(D.parent / "v539/measure.json")["compiler"],
        "binary",
    )
    grid = Counter(summary["grid"])
    check(
        sum(grid.values()) == 100
        and grid["flat/flat"] == 85
        and grid["missing/flat"] == 2
        and grid["timeout/timeout"] == 1,
        "default grid",
    )
    c = Counter()
    for a, b, n, equal, original, now in shared["rows"]:
        check(
            a >= b > 0 and equal is True and now == "flat" and (n > 0) == (a > b),
            "macro expansion",
        )
        c[now] += 1
        c["expanded_equal"] += 1
        c["with_definitions" if n else "no_definitions"] += 1
    c["rejected"] = sum(roles["rejected"].values())
    check(c == shared["totals"] and c["flat"] == 88 and c["rejected"] == 12, "shared")
    check(
        Counter(r[-2] for r in shared["rows"]) == {"flat": 87, "timeout": 1}, "baseline"
    )
    groups = roles["operations"]
    check(
        sum(groups.values()) == 88
        and sum(v for k, v in groups.items() if k.startswith("Upload/Download/")) == 65,
        "operations",
    )
    for i, kind in enumerate(("Upload", "Download")):
        check(
            sum(v for k, v in groups.items() if k.split("/")[i] == "absent")
            == sum(
                v
                for k, v in roles["unrepresented_role"].items()
                if k.startswith(kind + "/")
            ),
            "lost operation",
        )
    print(
        "100 project-distinct pairs. Default 85/87 flat, shared 88, both operations 65."
    )


if __name__ == "__main__":
    roles = D / "roles.json"
    if len(sys.argv) > 1:
        result = local(Path(sys.argv[1]))
        if not roles.exists() and sys.argv[2:] == ["--record"]:
            save(roles, result)
        check(result == pairs.read(roles), "role totals")
    verify(
        pairs.read(D / "summary.json"), pairs.read(D / "shared.json"), pairs.read(roles)
    )
