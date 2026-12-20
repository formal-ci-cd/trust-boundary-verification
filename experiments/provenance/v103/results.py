"""Do not overwrite the original eight false predictions for empty attempts."""

from presence import read, emit, digest, require, design
from collections import Counter, defaultdict
from pathlib import Path
import re, sys


def explain(d):
    text = (d / "result.log").read_text()
    rec = read(d / "row.json")
    require(digest(d / "result.log") == rec["log"], "trace")
    part = text.split("BEGIN_empty_attempt_V16")[1].split("END_empty_attempt_V16")[0]
    require("-- invariant !v16_empty_attempt" in part and "is false" in part, "label")
    changes = re.split(r"-> State: \d+\.\d+ <-", part)[1:]
    v = {}
    states = []
    for state in changes:
        v.update(
            re.findall(r"^\s+(\w+) = (\S+)\s*$", state.split("-> Input:")[0], re.M)
        )
        states.append(v.copy())
    a, b = states[-2:]
    require(
        a["pc_j0"] == "s1"
        and a["upload_filtered_j0_0"] == "TRUE"
        and a["upload_j0_s1_empty"] == "TRUE"
        and a["upload_j0_s1_input_empty"] == "FALSE",
        "input",
    )
    require(
        b["upload_j0_s1_attempted"] == "TRUE"
        and b["object_0"] == "FALSE"
        and b["v16_empty_attempt"] == "TRUE",
        "empty",
    )
    return dict(states=len(states), log=rec["log"], pc=b["pc_j0"])


def main(d):
    plan = dict(design())
    rows = read(d / "grid/rows.json")
    require(
        digest(d / "plan.json")
        == "fffc197cadb93587bedd247020dfef5c9ec72a5609981b7cf137d907bc17f7a4"
        and read(d / "plan.json") == plan
        and rows.keys() == plan.keys(),
        "plan",
    )
    groups = defaultdict(Counter)
    extra = {}
    pairs = defaultdict(dict)
    for k, r in rows.items():
        x = plan[k]["x"]
        val = r["methods"]["sat"]["answer"]
        require(
            val == r["methods"]["backward"]["answer"]
            and set(val.values()) <= {"reach", "unreachable"},
            "compare",
        )
        diff = [
            n
            for n, bit in plan[k]["expect"].items()
            if val[n] != ("reach" if bit else "unreachable")
        ]
        require(diff == r["diff"], "original label")
        if diff:
            require(
                diff == ["empty_attempt"]
                and x["assume"]
                and x["mode"] == "opaque"
                and x["save"]
                and not x["other"],
                "group",
            )
            extra[k] = explain(d / "grid" / k / "sat")
        cohort = "before" if x["assume"] else "free"
        pairs[tuple((t, z) for t, z in x.items() if t != "assume")][cohort] = val
        for bucket in [cohort, cohort + "/" + x["mode"]]:
            g = groups[bucket]
            g["n"] += 1
            g["initial_misses"] += bool(diff)
            g["enabled"] += x["save"]
            g["blocked_attempt"] += x["save"] and val["attempt"] == "unreachable"
            g.update(t for t, b in val.items() if b == "reach")
    changes = Counter()
    require(len(pairs) == 160 and len(extra) == 8, "scope")
    for table in pairs.values():
        x, y = table["free"], table["before"]
        for n in x:
            changes[n] += x[n] != y[n]
    emit(
        d / "summary.json",
        dict(
            rows=digest(d / "grid/rows.json"),
            groups=groups,
            changed=changes,
            misses=extra,
        ),
    )
    print(groups["before"], groups["free"], changes)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
