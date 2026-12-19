"""Recount structural coverage using two independent views of positions and operations."""

import json
import sys
from collections import Counter
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v40"))
from audit import DIRECT, check_position, digest, read, require
from tally import collect

# The v40 audit module pins the older v6 reports, not the lexical input rows.
PINS = {
    "confirm": "6116ea1b9e188535625ee0d5cd401d3391d02acdf7ede68d773b6669093bb7dd",
    "dev": "d74094eb8009240a8f26f799dd9f34b6047c17daa174392b7448b272e34e60c1",
    "fields": "51d69a94b5a1114c5812e19ceb940b6c8b263eb6dda4701a9af4c1876a29762e",
}


def items(d):
    for tag, sha in PINS.items():
        require(digest(d / (tag + ".jsonl")) == sha, "lexical input " + tag)
    table = collect(d)
    require(read(d / "table/local.json") == table, "table")
    report = read(d / "table/summary.json")
    require(report["records_sha"] == digest(d / "base/records.json"), "records")
    for site, r in zip(table, read(d / "base/records.json"), strict=True):
        model = (
            None if r["exit"] else read(d / "base" / r["key"] / "model.smv.map.json")
        )
        direct = {}
        for sub in site["sites"]:
            if sub["action"] not in DIRECT:
                continue
            key = (sub["src"], sub["ref"], sub["line"], sub["via"])
            require(
                key not in direct and check_position(sub, model) == sub["grade"],
                "operation",
            )
            direct[key] = sub
        yield site, r, direct, model


def coverage(model):
    receipts = model.get("object_receipts", [])
    members = model.get("member_receipts", [])
    pool = {r["object"] for r in receipts}
    declared = {o["id"]: o for o in model["objects"] if o["id"] in pool}
    inventory = {o: [] for o in pool}
    for m in model["members"]:
        if m["object"] in pool:
            inventory[m["object"]].append(m["relative_path"])
    seen = Counter()
    for r in receipts:
        obj = declared[r["object"]]
        named = any(
            (m["job"], m["step"], m["object"]) == (r["job"], r["step"], r["object"])
            and m["destination"] == join(r["destination"], m["relative_path"])
            for m in members
        )
        paths = inventory[obj["id"]]
        shape = (
            "concrete"
            if named
            else "no-member"
            if not paths
            else "empty-relative"
            if not any(paths)
            else "other"
        )
        seen[("cache" if obj["cache"] else "artifact") + "/" + shape] += 1
    require(bool(members) == any(k.endswith("/concrete") for k in seen), "receipt")
    return seen


def join(root, rel):
    return root if not rel else root.rstrip("/") + "/" + rel


def compare(before, after):
    require(
        read(before / "table/summary.json") == read(V / "v41/summary.json"), "baseline"
    )
    require(
        digest(before / "fields.jsonl") == digest(after / "fields.jsonl"), "same fields"
    )
    counters = {
        key: Counter()
        for key in (
            "inputs",
            "groups",
            "positions",
            "changed",
            "location",
            "scope",
            "candidate",
            "diagnostics_added",
            "diagnostics_removed",
            "candidate_receipts",
            "reasons",
            "remaining_path_kinds",
            "remaining_dependencies",
            "setup",
            "prior_receipts",
        )
    }
    for old, new in zip(items(before), items(after), strict=True):
        l, a, x, m0 = old
        r, b, y, m1 = new
        require(
            a["source"] == b["source"]
            and l["key"] == r["key"]
            and x.keys() == y.keys(),
            "same source",
        )
        delta = (
            "unchanged"
            if a == b
            else "acceptance"
            if a["exit"] != b["exit"]
            else "model"
            if a.get("model") != b.get("model")
            else "mapping"
        )
        counters["inputs"][delta] += 1
        for slot in ["group", "scope"]:
            counters["groups" if slot == "group" else slot][
                l[slot] + " -> " + r[slot]
            ] += 1

        def group(row, info):
            return (
                row["group"] + "/" + info["material"]
                if row["scope"] == "candidate"
                else "outside"
            )

        if "candidate" in (r["scope"], l["scope"]):
            counters["candidate"][group(l, a) + " -> " + group(r, b)] += 1
        if m0 and a["media"]:
            counters["prior_receipts"].update(coverage(m0))
        if m1 and b["media"]:
            counters["candidate_receipts"].update(coverage(m1))
        counters["diagnostics_added"].update(set(r["diagnoses"]) - set(l["diagnoses"]))
        counters["diagnostics_removed"].update(
            set(l["diagnoses"]) - set(r["diagnoses"])
        )
        for k in x:
            i, j = x[k], y[k]
            change = i["grade"] + " -> " + j["grade"]
            counters["positions"][change] += 1
            if i["grade"] != j["grade"]:
                counters["changed"][
                    i["action"] + " / " + i["cause"] + " / " + change
                ] += 1
                counters["location"][r["key"].split("-")[0] + " / " + change] += 1
            if j["grade"] in ("none", "partial"):
                counters["reasons"][j["cause"]] += 1
                if j["cause"] == "workspace-path":
                    counters["remaining_path_kinds"][
                        "+".join(j["paths"]) or "empty"
                    ] += 1
                    counters["remaining_dependencies"][
                        "+".join(j["dependencies"]) or "none"
                    ] += 1
        for i, j in zip(l["sites"], r["sites"], strict=True):
            if i["action"] not in DIRECT and i["mode"] in ("explicit", "expression"):
                counters["setup"][i["grade"] + " -> " + j["grade"]] += 1
    report = read(after / "table/summary.json")
    require(
        sum(counters["positions"].values()) == 1028
        and sum(counters["inputs"].values()) == 1000,
        "volume",
    )
    require(counters["reasons"] == report["total"]["failure_reasons"], "gaps")
    counts = read(after / "base/summary.json")["total"]
    return {
        "records_sha": report["records_sha"],
        "features_sha": digest(after / "fields.jsonl"),
        "totals": {
            k: counts[k]
            for k in ("n", "compiled", "flat", "save", "receive", "named", "material")
        },
        "all": report["total"]["all"],
        "by_input": report["total"]["groups"],
        **counters,
    }


if __name__ == "__main__":
    before, after, path = map(Path, sys.argv[1:])
    result = compare(before, after)
    with path.open("x") as target:
        json.dump(result, target, sort_keys=True, indent=2)
        target.write("\n")
    for k in ("totals", "positions", "candidate_receipts", "candidate", "reasons"):
        print(k, result[k])
