"""Reconcile fixed offline SARIF records with the saved v340/v343 verdicts."""

import json
import re
import sys
from collections import Counter
from pathlib import Path

from design356 import (
    EXAMPLES,
    HERE,
    NAMES,
    PIN,
    ZIZMOR,
    V,
    check,
    contrasts,
    design,
    digest,
    encode,
    need,
    prepare,
    read,
    workflows,
)

sys.path[:0] = [str(V / "v203"), str(V / "v185")]
from compare185 import RULE_SETS
from compare203 import alert, signature

TOOLS = ("default", "broad", "zizmor")
PACK = "codeql/actions-queries/0.6.41/"
ARTIFACT = "actions/artifact-poisoning/critical"


def scan_one(d, k, row, z):
    """Use the v311 gate plus check both completion logs and pack inventory."""
    got = alert(d, k, row, z)
    sid = row["scanner"]
    folder = d / "codeql" / sid
    zbase = d / "zizmor" / sid
    finish = zbase.with_suffix(".log").read_text().splitlines()
    for name in NAMES:
        ending = f"/{sid}/.github/workflows/{name}"
        need(
            sum("completed " in v and v.endswith(ending) for v in finish) == 1,
            (k, name),
        )
        need(
            f"Done extracting /tmp{ending}" in (folder / "db.log").read_text(),
            (k, name),
        )
    paths = {"zizmor": zbase.with_suffix(".sarif")}
    rules = {}
    for tool in TOOLS[:2]:
        paths[tool] = folder / f"{tool}.sarif"
        log = (folder / f"{tool}.log").read_text()
        packs = re.findall(
            r"/tmp/home/\.codeql/packages/codeql/actions-queries/([^/]+)/", log
        )
        need(packs and set(packs) == {PACK.split("/")[2]}, (k, tool, "pack"))
        (run,) = read(paths[tool].read_bytes())["runs"]
        rules[tool] = sorted(r["id"] for r in run["tool"]["driver"]["rules"])
        need(ARTIFACT in rules[tool], (k, tool, "rule"))
        need(
            all(
                x.get("level") not in ("error", "warning")
                for inv in run["invocations"]
                for x in inv["toolExecutionNotifications"]
            ),
            (k, tool, "notification"),
        )
    return got, rules, {t: digest(paths[t].read_bytes()) for t in TOOLS}


def measure(d):
    rows = prepare(d, True)
    z = read((d / "zizmor.json").read_bytes())
    need(
        z["binary"] == ZIZMOR
        and z["runs"].keys() == {r["scanner"] for r in rows.values()},
        "zizmor",
    )
    need(
        (d / "codeql/version-0.txt").read_text().splitlines()[0]
        == "CodeQL command-line toolchain release 2.27.6.",
        "version",
    )
    classes, records, files = {}, {}, {}
    rules = None
    for k, row in rows.items():
        signals, inventory, files[k] = scan_one(d, k, row, z)
        if rules is None:
            rules = inventory
        need(inventory == rules, k)
        name = digest(encode(signals))[:16]
        need(classes.setdefault(name, signals) == signals, "class hash collision")
        records[k] = name
    return {
        "panel": PIN,
        "zizmor": ZIZMOR,
        "pack": PACK,
        "rules": rules,
        "classes": classes,
        "records": records,
    }, files


def checked(data):
    rows, pairs = design()
    check(rows, pairs)
    need(
        data["panel"] == PIN and data["zizmor"] == ZIZMOR and data["pack"] == PACK,
        "versions",
    )
    need(data["rules"].keys() == RULE_SETS.keys(), "suites")
    for t, h in RULE_SETS.items():
        need(digest("\n".join(data["rules"][t]).encode()) == h, t)
    ids = data["records"]
    need(
        ids.keys() == rows.keys() and set(ids.values()) == data["classes"].keys(),
        "cohort",
    )
    alerts = {}
    for k, tag in ids.items():
        item = data["classes"][tag]
        need(set(item) == set(TOOLS) and digest(encode(item))[:16] == tag, k)
        files = workflows(k)
        for tool, group in item.items():
            need(type(group) is list and group == sorted(group), k)
            for rule, positions in group:
                need(rule and positions and positions == sorted(positions), k)
                need(
                    rule.startswith("zizmor/")
                    if tool == "zizmor"
                    else rule in data["rules"][tool],
                    k,
                )
                for file, start, end in positions:
                    need(
                        file in NAMES
                        and type(start) is type(end) is int
                        and 1 <= start <= end <= len(files[file].splitlines()),
                        k,
                    )
        alerts[k] = item
    return rows, pairs, alerts


def differences(l, r):
    return [int(len(l) != len(r)), int(signature(l) != signature(r)), int(l != r)]


def summarize(data):
    rows, pairs, alerts = checked(data)
    groups = {}
    scanners = {}
    cross = Counter()
    for tool in TOOLS:
        files = [x[tool] for x in alerts.values()]
        scanners[tool] = {
            "complete": len(files),
            "with_alerts": sum(map(bool, files)),
            "total_alerts": sum(map(len, files)),
            "by_rule": dict(Counter(rule for group in files for rule, _ in group)),
            "unique_location_sets": len({encode(g) for g in files}),
        }
    for tag, i, j in contrasts(rows, pairs):
        row = groups.setdefault(
            tag,
            {
                "pairs": 0,
                "main_0_to_1": 0,
                "main_1_to_0": 0,
                "branch_changed": 0,
                "entry_changed": 0,
                "changes": {t: [0, 0, 0] for t in (*TOOLS, "any")},
            },
        )
        row["pairs"] += 1
        a, b = rows[i], rows[j]
        if tag == "one_line":
            primary = a["main"] != b["main"]
            entry = a["entry"] != b["entry"]
            if primary:
                cross["both" if entry else "main_only"] += 1
            elif entry:
                cross[
                    "only_branch_existence"
                    if a["branch"] != b["branch"]
                    else "only_mixed_vs_all"
                ] += 1
            else:
                cross["neither"] += 1
        if a["main"] != b["main"]:
            row[f"main_{a['main']}_to_{b['main']}"] += 1
        for label in ("branch", "entry"):
            row[label + "_changed"] += a[label] != b[label]
        ds = {t: differences(alerts[i][t], alerts[j][t]) for t in TOOLS}
        ds["any"] = [max(col) for col in zip(*ds.values(), strict=True)]
        for t, vals in ds.items():
            row["changes"][t] = [
                x + y for x, y in zip(row["changes"][t], vals, strict=True)
            ]
    examples = {
        k: {
            **{
                n: rows[k][n]
                for n in (
                    "success",
                    "failure",
                    "main",
                    "entry",
                    "branch",
                    "only_yes",
                    "only_no",
                )
            },
            "signature": data["records"][k],
        }
        for k in EXAMPLES
    }
    return {
        "examples": examples,
        "posthoc_one_line_main_vs_entry": dict(cross),
        "main_positive": sum(r["main"] for r in rows.values()),
        "tools": scanners,
        "groups": groups,
        "changes_order": [
            "count",
            "rule_and_file_multiset",
            "also_start_and_end_lines",
        ],
    }


def save(name, x):
    with (HERE / name).open("x") as f:
        json.dump(x, f, sort_keys=True, indent=2)
        f.write("\n")


def load(name):
    return read((HERE / name).read_bytes())


def main():
    if len(sys.argv) > 1:
        data, files = measure(Path(sys.argv[1]))
        if "--publish" in sys.argv:
            result = summarize(data)
            save("scanners.json", data)
            save("sarif-hashes.json", files)
            save("summary.json", result)
        need(data == load("scanners.json"), "normalized SARIF")
        if "--replay" not in sys.argv:
            need(files == load("sarif-hashes.json"), "exact SARIF")
    data = load("scanners.json")
    provenance = load("sarif-hashes.json")
    need(
        provenance.keys() == data["records"].keys()
        and all(
            set(row) == set(TOOLS)
            and all(re.fullmatch("[0-9a-f]{64}", v) for v in row.values())
            for row in provenance.values()
        ),
        "provenance",
    )
    result = summarize(data)
    need(result == load("summary.json"), "summary")
    print("main", result["main_positive"], "tools", result["tools"])
    for name in ("one_line", "sender", "rights", "v343"):
        print(name, result["groups"][name])


if __name__ == "__main__":
    main()
