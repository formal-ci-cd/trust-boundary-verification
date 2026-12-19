"""Offline structural census. No workflow, action, or generated SMV is executed."""

import collections
import hashlib
import json
import re
import sys
from pathlib import Path

import yaml


def require(cond, msg):
    if not cond:
        raise ValueError(msg)


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def read(p):
    return json.loads(p.read_bytes())


def shape(o, step, doc):
    paths = o["patterns"]
    if any(set(p) & set("*?[") for p in paths):
        return "glob"
    if len(paths) > 1:
        return "multiple"
    if paths == [o["path"] + "/"]:
        return "directory"
    if paths != [o["path"]]:
        return "other"
    if not o["cache"]:
        return "single"
    loc = re.fullmatch(
        r"(?:\./)?input\.yml:jobs\.([^.]+)\.steps\[(\d+)\]", step["source"]
    )
    if not loc:
        return "single-unlinked"
    action = doc["jobs"][loc[1]]["steps"][int(loc[2])]
    if action.get("uses", "").split("@")[0] not in (
        "actions/cache",
        "actions/cache/save",
    ):
        return "single-unlinked"
    raw = action["with"]["path"].strip()
    if raw.endswith(("/", "\\")):
        return "directory-syntax"
    if raw in ("~", ".", "./", "${{ github.workspace }}"):
        return "root"
    return "single"


def summary(base, kind):
    orig = read(base / "base/records.json")
    rows = read(kind / "records.json")
    require(
        len(orig) == len(rows) == 1000 and len(set(r["key"] for r in rows)) == 1000,
        "sample",
    )
    require(read(kind / "summary.json")["sha"] == digest(kind / "records.json"), "kind")
    totals = collections.defaultdict(collections.Counter)
    for old, row in zip(orig, rows, strict=True):
        require(
            old["source"] == row["source"]
            and old["key"] == row["key"]
            and old["exit"] == row["exit"],
            "identity",
        )
        if row["exit"]:
            continue
        d = kind / row["key"]
        p = d / "model.smv.map.json"
        require(digest(p) == row["mapping"], "mapping")
        m = read(p)
        rec = m.get("object_receipts", [])
        if not rec:
            continue
        if m.get("member_receipts", []):
            totals["receivers"]["base" if old["named"] else "condition"] += 1
            continue
        totals["receivers"]["unresolved"] += 1
        require(not old["named"] and not row["named"], "unresolved")
        require(digest(d / "input.yml") == row["source"], "original")
        doc = yaml.load((d / "input.yml").read_text(), Loader=yaml.BaseLoader)
        ids = collections.Counter(x["object"] for x in rec)
        objects = {o["id"]: o for o in m["objects"] if o["id"] in ids}
        require(set(ids) == set(objects), "receipt owners")
        kinds = set()
        roots = set()
        for key, o in objects.items():
            medium = "C" if o["cache"] else "A"
            step = m["ir"]["jobs"][o["job"]]["steps"][o["step"]]
            label = medium + "/" + shape(o, step, doc)
            names = [x["relative_path"] for x in m["members"] if x["object"] == key]
            totals["members"][
                label
                + (
                    "/absent"
                    if not names
                    else "/empty"
                    if not any(names)
                    else "/concrete"
                )
            ] += 1
            codes = {
                x["code"]
                for x in m["ir"]["diagnostics"]
                if x["source"] == step["source"]
            }
            if label == "A/single":
                totals["single_artifact"][
                    "overlap" if "upload-kind-overlap" in codes else "other"
                ] += 1
            kinds.add(label)
            roots.add((label, step["source"]))
            totals["objects"][label] += 1
            totals["receipts"][label] += ids[key]
        require("".join(sorted({k[0] for k in kinds})) == row["media"], "media")
        for k in kinds:
            totals["input_overlap"][k] += 1
        for k, _ in roots:
            totals["sites_by_shape"][k] += 1
        totals["inputs"]["+".join(sorted(kinds))] += 1
        totals["contains_single"][
            "single" if any(x.endswith("/single") for x in kinds) else "other_only"
        ] += 1
        totals["by_partition"][row["key"].split("-")[0]] += 1
    require(
        totals["receivers"] == {"base": 7, "condition": 26, "unresolved": 60}
        and sum(totals["inputs"].values()) == 60,
        "receivers",
    )
    return dict(
        base=digest(base / "base/records.json"),
        conditional=digest(kind / "records.json"),
        **totals,
    )


if __name__ == "__main__":
    base, kind, p = map(Path, sys.argv[1:])
    result = summary(base, kind)
    with p.open("x") as f:
        json.dump(result, f, sort_keys=True, indent=2)
        f.write("\n")
    for k in (
        "inputs",
        "objects",
        "input_overlap",
        "single_artifact",
        "receipts",
        "members",
    ):
        print(k, result[k])
