"""Structural coverage of conditional receipt names only, on the same pinned corpus."""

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
    path = root / row["key"] / "model.smv.map.json"
    require(
        digest(path) == row["mapping"]
        and digest(path.with_suffix("").with_suffix("")) == row["model"],
        "source",
    )
    return read(path)


def receipt(r):
    return (r["job"], r["step"], r["object"], r["relative_path"], r["destination"])


def summary(a):
    base = read(a.prior / "base/records.json")
    require(
        digest(a.prior / "base/records.json") == read(a.reference)["records_sha"],
        "baseline records",
    )
    keys = read(a.prior / "table/local.json")
    rows = read(a.out / "records.json")
    require(len(rows) == 1000, "cohort")
    counts = Counter()
    volumes = Counter()
    changes = Counter()
    by_group = Counter()
    shapes = Counter()
    for r, s, k in zip(base, rows, keys, strict=True):
        require(
            r["key"] == s["key"] == k["key"]
            and r["source"] == s["source"] == k["sha"]
            and r["exit"] == s["exit"],
            "same input",
        )
        if s["exit"]:
            counts["rejected"] += 1
            continue
        require(s["flat"] and r["flat"], "load")
        counts["compiled"] += 1
        before = observed(a.prior / "base", r)
        after = observed(a.out, s)
        require(before["objects"] == after["objects"], "objects")
        choices = after["upload_kind_conditions"]
        objs = {o["id"]: o for o in after["objects"]}
        if choices:
            counts["choices"] += 1
        volumes["objects_with_choice"] += len(choices)
        volumes["choices"] += len(set(choices.values()))
        a1 = {
            (o["object"], o["job"], o["step"], o["destination"])
            for o in before.get("object_receipts", [])
        }
        a2 = {
            (o["object"], o["job"], o["step"], o["destination"])
            for o in after.get("object_receipts", [])
        }
        require(a1 == a2, "object receipt sites")
        if not a1:
            continue
        counts["receivers"] += 1
        known = {receipt(t) for t in before.get("member_receipts", [])}
        selected = {receipt(t) for t in after.get("member_receipts", [])}
        require(known <= selected, "lost")
        extra = selected - known
        for j, t, obj, rel, dest in extra:
            o = objs[obj]
            if obj in choices:
                require(
                    not o["cache"]
                    and o["patterns"] == [o["path"]]
                    and rel == o["path"].split("/")[-1],
                    "conditional",
                )
                volumes["direct_receipts"] += 1
            else:
                seq = after["ir"]["jobs"][o["job"]]["steps"]
                require(
                    any(
                        d["code"] == "upload-kind-relay"
                        and d["source"] == seq[o["step"]]["source"]
                        for d in after["ir"]["diagnostics"]
                    ),
                    "relay",
                )
                require(
                    any(
                        m["object"] == obj
                        and m["relative_path"] == rel
                        and m["source_file"]
                        for m in after["members"]
                    ),
                    "relay source",
                )
                volumes["relay_receipts"] += 1
            require(
                any(
                    i == obj
                    and j0 == j
                    and s0 == t
                    and dest == d.rstrip("/") + "/" + rel
                    for i, j0, s0, d in a1
                ),
                "location",
            )
        counts["prior_named"] += bool(known)
        counts["newly_named_only_if_regular"] += not known and bool(extra)
        counts["with_conditional_names"] += bool(extra)
        counts["unnamed"] += not selected
        volumes["prior_receipts"] += len(known)
        volumes["additional_receipts"] += len(extra)
        changes[r["material"] + " -> " + s["material"]] += 1
        label = "known" if known else "conditional" if extra else "unresolved"
        by_group[k["group"] + "/" + label] += 1
        shapes[label + "/" + r["media"]] += 1
    return {
        "counts": counts,
        "volume": volumes,
        "change": changes,
        "groups": by_group,
        "media": shapes,
        "sha": digest(a.out / "records.json"),
    }


def main(a):
    if not a.audit:
        a.out.mkdir()
        scan.FLAGS = [*scan.FLAGS, "--branch-upload-kind"]
        opts = SimpleNamespace(
            destination=a.out, mode="assume-upload-input", flatten=True
        )
        with ThreadPoolExecutor(12) as pool:
            rows = list(
                pool.map(
                    lambda x: scan.run(a.binary.resolve(), opts, x),
                    scan.inputs(Path("outputs")),
                )
            )
        write(a.out / "records.json", rows)
    totals = summary(a)
    if not a.audit:
        write(a.out / "summary.json", totals)
    require(totals == read(a.out / "summary.json"), "recount")
    print(totals)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for key in ("binary", "prior", "out"):
        p.add_argument(key, type=Path)
    p.add_argument("--reference", type=Path, default=V / "v42/comparison.json")
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
