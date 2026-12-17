"""Check public aggregates against each other, not against unpublished raw logs."""

import json
from collections import Counter
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]


def read(n, name):
    return json.loads((BASE / f"v{n}" / (name + ".json")).read_text())


def check(ok, context):
    if not ok:
        raise ValueError(context)


def partition(values):
    overall = Counter(values["overall"])
    direct = Counter(values["direct"])
    n = values["n"]
    known = {"present", "absent", "unknown"}
    check(n > 0 and set(overall) <= known and set(direct) <= known, "vocabulary")
    check(
        sum(overall.values())
        == sum(direct.values())
        == sum(values["direct_exits"].values())
        == sum(values["direct_consistency"].values())
        == n,
        "denominator",
    )
    left, right = Counter(), Counter()
    for key, count in values["changes"].items():
        old, new = key.split(" -> ")
        check(
            (old == new or old == "unknown") and isinstance(count, int) and count >= 0,
            "conflicting dispositions",
        )
        left[old] += count
        right[new] += count
    check(direct == left and overall == right, "joint table")
    return direct, overall


def run():
    current = read(14, "results")
    check(current["complete_inputs"], "running")
    totals = Counter()
    direct = Counter()
    print("集計の照合　（生ログの再検証は別途必要）")
    print("対象　　検査　　候補あり　到達　不達　未決")
    for group, label in (("dev", "開発用"), ("confirm", "確認用")):
        g = current["groups"][group]
        population = read(6, "population")[group]
        recompiled = read(15, "delta")["baseline"][group]
        named = read(11, "results")[group]
        check(
            current["loaded"][group]
            == population["accepted"]["accepted"]
            == recompiled["load"]
            == recompiled["converted"],
            "load",
        )
        check(
            recompiled["inputs"]
            == recompiled["converted"] + recompiled["rejected"]
            == sum(population["inputs"].values())
            == 500,
            "source set",
        )
        check(
            g["member"]["n"] <= g["object"]["n"] <= g["save"]["n"] <= recompiled["converted"],
            "inclusion",
        )
        for k, title in (("save", "保存　"), ("object", "受信　"), ("member", "個別　")):
            x = g[k]
            n = x["n"]
            first, last = partition(x)
            check(n == named[k], "named denominator")
            if k != "member":
                check(n == recompiled[k], "recompiled")
            if k != "save":
                edge = read(13, "results")[f"{group}-{k}"]
                check(
                    edge["status"] == x["instant"] == {"proved": n} and edge["models"] == n,
                    "edge integrity",
                )
            else:
                check(x["direct_consistency"] == {"proved": n}, "source")
            direct.update(first)
            totals.update(last)
            print(
                label,
                title,
                f"{n:8d}",
                *(f"{last[z]:6d}" for z in ("present", "absent", "unknown")),
            )
    print("直接検査", dict(direct), "追加検査後", dict(totals))
    audit = read(14, "replay-audit")
    trials = read(9, "restricted")
    for g in ("dev", "confirm"):
        for k in ("prefix", "transitions"):
            count = sum(v["measurements"][k] for v in trials[g].values())
            check(audit[g]["accepted" if k == "prefix" else k] == count, "replay " + k)
    design = read(6, "synthetic")
    initial = design["initial"]
    check(initial["complete"] + initial["vacuous"] == design["pairs"] == 288, "paths")
    check(
        initial["write_change"] <= initial["changed"] <= initial["linked"] <= initial["complete"],
        "pair groups",
    )
    for suite, stats in read(6, "contrast").items():
        check(stats["counts"]["scans"] == 2 * design["pairs"], suite)
        for k, v in stats["contrast"].items():
            check(v["pairs"] == initial["complete" if k == "complete" else "vacuous"], "scenarios")
            check(
                3 * v["triples"] == 2 * v["pairs"] and v["same_rules_locations"] == v["triples"],
                "contrast",
            )
    check(
        read(15, "delta")["member_identical"]
        and not read(15, "delta")["baseline"]["paired"]["verdict_changes"],
        "valid transfer",
    )
    for j, v in read(15, "permissions").items():
        if j == "logs":
            continue
        exp = sum(x["match"] for x in read(10, "results")[j].values())
        check(exp == v["same_answers"], "permissions")
    print("照合完了")


if __name__ == "__main__":
    run()
