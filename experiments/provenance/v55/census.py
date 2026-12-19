"""Compare single-file hypotheses under the same closed offline input cohort."""

import argparse
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v16"))
import scan
from scan import digest, require, write


def read(p):
    return json.loads(p.read_bytes())


def observed(root, row):
    p = root / row["key"] / "model.smv.map.json"
    require(
        digest(p) == row["mapping"]
        and digest(p.with_name("model.smv")) == row["model"],
        "artifact",
    )
    return read(p)


def receipt(x):
    return (x["object"], x["job"], x["step"], x["relative_path"], x["destination"])


def summary(a):
    roots = [a.prior / "base", a.artifact, a.out]
    pins = read(V / "v54/shapes.json")
    require(
        [digest(d / "records.json") for d in roots[:2]]
        == [pins["base"], pins["conditional"]],
        "prior records",
    )
    rows = [read(d / "records.json") for d in roots]
    require(len(rows[-1]) == 1000, "inputs")
    keys = read(a.prior / "table/local.json")
    count = Counter()
    grid = Counter()
    subsets = Counter()
    counts = Counter()
    by_media = Counter()
    for orig, pre, post, info in zip(*rows, keys, strict=True):
        require(
            orig["key"] == pre["key"] == post["key"] == info["key"]
            and orig["source"] == pre["source"] == post["source"] == info["sha"]
            and orig["exit"] == pre["exit"] == post["exit"],
            "input",
        )
        if post["exit"]:
            count["rejected"] += 1
            continue
        require(orig["flat"] and pre["flat"] and post["flat"], "load")
        count["flat"] += 1
        x, y = observed(a.artifact, pre), observed(a.out, post)
        for k in ["objects", "members", "upload_kind_conditions"]:
            require(x[k] == y[k], k)
        obj = lambda m: {
            (r["object"], r["job"], r["step"], r["destination"])
            for r in m.get("object_receipts", [])
        }
        require(obj(x) == obj(y), "object receipts")
        choices = y["cache_kind_conditions"]
        count["with_assumption"] += bool(choices)
        counts["assumed_objects"] += len(choices)
        counts["variables"] += len(set(choices.values()))
        if not obj(y):
            continue
        count["receivers"] += 1
        left = {receipt(m) for m in x.get("member_receipts", [])}
        right = {receipt(m) for m in y.get("member_receipts", [])}
        require(left <= right, "lost receipts")
        objects = {o["id"]: o for o in y["objects"]}
        for r in y.get("member_receipts", []):
            i = r["object"]
            if receipt(r) in left:
                require("cache_kind_condition" not in r, "reclassification")
                continue
            o = objects[i]
            require(
                o["cache"]
                and r["root_file"]
                and r["relative_path"] == ""
                and r["destination"] == o["path"]
                and o["patterns"] == [o["path"]]
                and r["cache_kind_condition"] == choices[i],
                "source shape",
            )
            require(
                (i, r["job"], r["step"], r["destination"]) in obj(y),
                "no parent receipt",
            )
        counts["previous_receipts"] += len(left)
        counts["additional_receipts"] += len(right - left)
        count["with_new_sites"] += bool(right - left)
        group = (
            "base"
            if orig["named"]
            else "artifact"
            if left
            else "cache"
            if right
            else "unresolved"
        )
        grid[info["group"] + "/" + group] += 1
        subsets[post["key"].split("-")[0] + "/" + group] += 1
        by_media[group + "/" + post["media"]] += 1
        count[group] += 1
    require(
        count["base"] == 7 and count["artifact"] == 26 and count["receivers"] == 93,
        "cohort",
    )
    return dict(
        binary=digest(a.binary),
        sha=digest(a.out / "records.json"),
        inputs=count,
        volume=counts,
        groups=grid,
        partition=subsets,
        media=by_media,
    )


def main(a):
    if not a.audit:
        a.out.mkdir()
        scan.FLAGS += ["--branch-upload-kind", "--branch-cache-kind"]
        opts = SimpleNamespace(
            destination=a.out, mode="assume-upload-input", flatten=True
        )
        with ThreadPoolExecutor(10) as pool:
            rows = list(
                pool.map(
                    lambda x: scan.run(a.binary.resolve(), opts, x),
                    scan.inputs(Path("outputs")),
                )
            )
        write(a.out / "records.json", rows)
    result = summary(a)
    if not a.audit:
        write(a.out / "summary.json", result)
    require(result == read(a.out / "summary.json"), "recount")
    print(result)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "prior", "artifact", "out"):
        p.add_argument(k, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
