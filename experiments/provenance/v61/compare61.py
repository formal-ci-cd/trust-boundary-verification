"""Compare fixed, offline structural inventories, never feasibility on public workflows."""

import argparse
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path
from types import SimpleNamespace

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v16"))
import scan
from scan import require, digest, write

FLAGS = ("--match-cache-demands", "--branch-upload-kind", "--branch-cache-kind")
LABELS = ["".join(bits) for bits in product("01", repeat=3)]


def read(p):
    return json.loads(p.read_bytes())


def details(root, row, k):
    d = root / row["key"]
    p = d / "model.smv.map.json"
    require(
        digest(p) == row["mapping"]
        and digest(d / "model.smv") == row["model"]
        and digest(d / "input.yml") == row["source"]
        and row["flat"],
        "artifact",
    )
    m = read(p)
    require(
        bool(m.get("match_cache_demands")) == (k[0] == "1")
        and ("upload_kind_conditions" in m) == (k[1] == "1")
        and ("cache_kind_conditions" in m) == (k[2] == "1"),
        "switches",
    )
    receivers = {
        (s["job"], s["step"], s["object"], s["destination"])
        for s in m.get("object_receipts", [])
    }
    named = set()
    cache = set()
    for r in m.get("member_receipts", []):
        if "cache_kind_condition" in r:
            require(
                r.get("root_file")
                and r["cache_kind_condition"]
                == m["cache_kind_conditions"][r["object"]],
                "label",
            )
        item = (r["job"], r["step"], r["object"], r["destination"], r["relative_path"])
        named.add(item)
        if any(o["id"] == r["object"] and o["cache"] for o in m["objects"]):
            cache.add(item)
    require(len(named) == row["named"], "unique names")
    return receivers, named, cache, m["objects"]


def compare(a):
    by = {k: read(a.out / k / "records.json") for k in LABELS}
    keys = read(a.prior / "table/local.json")
    require(len(keys) == 1000 and len(set(r["key"] for r in keys)) == 1000, "size")
    counts = {k: Counter() for k in LABELS}
    contrasts = {k: Counter() for k in LABELS[:4]}
    cells = Counter()
    for i, entry in enumerate(keys):
        old = by["000"][i]
        seen = {}
        for k in LABELS:
            row = by[k][i]
            require(
                len(by[k]) == 1000
                and row["key"] == entry["key"]
                and row["source"] == entry["sha"]
                and row["exit"] == old["exit"],
                "fixed input",
            )
            if row["exit"]:
                continue
            seen[k] = details(a.out / k, row, k)
            recv, names, _, objs = seen[k]
            require(seen["000"][0] == recv and seen["000"][3] == objs, "objects")
            counts[k].update(
                {
                    "flat": 1,
                    "receivers": int(bool(recv)),
                    "named": int(bool(names)),
                    "complete_named": int(bool(names) and entry["group"] == "complete"),
                    "sites": len(names),
                    "objects_at_receipts": len(recv),
                }
            )
        if not seen or not seen["000"][0]:
            continue
        pattern = "".join("1" if seen[k][1] else "0" for k in LABELS)
        cells[pattern] += 1
        for k in LABELS[:4]:
            left = seen[k][1]
            right = seen["1" + k[1:]][1]
            lost = left - right
            added = right - left
            require(lost <= seen[k][2] and added <= seen["1" + k[1:]][2], "media")
            contrasts[k].update(
                dict(
                    lost_inputs=int(bool(left) and not right),
                    added_inputs=int(not left and bool(right)),
                    lost_sites=len(lost),
                    added_sites=len(added),
                    lost_including_partial=int(bool(lost)),
                    added_including_partial=int(bool(added)),
                )
            )
        for k in LABELS:
            for j in (1, 2):
                if k[j] == "0":
                    new = k[:j] + "1" + k[j + 1 :]
                    require(seen[k][1] <= seen[new][1], "hypothesis loss")
    return dict(
        binary=digest(a.binary),
        options=FLAGS[:],
        layout=LABELS,
        counts=counts,
        match_deltas=contrasts,
        cells=cells,
        records={k: digest(a.out / k / "records.json") for k in LABELS},
    )


def main(a):
    if not a.audit:
        a.out.mkdir()
        base = scan.FLAGS[:]
        for k in LABELS:
            dest = a.out / k
            dest.mkdir()
            scan.FLAGS = base + [
                flag for flag, v in zip(FLAGS, k, strict=True) if v == "1"
            ]
            opts = SimpleNamespace(
                destination=dest, mode="assume-upload-input", flatten=True
            )
            with ThreadPoolExecutor(9) as pool:
                rows = list(
                    pool.map(
                        lambda x: scan.run(a.binary.resolve(), opts, x),
                        scan.inputs(Path("outputs")),
                    )
                )
            write(dest / "records.json", rows)
            print(k, len(rows), sum(bool(r.get("named")) for r in rows), flush=True)
    result = compare(a)
    p = a.out / "summary.json"
    if not a.audit:
        write(p, result)
    require(json.loads(json.dumps(result)) == read(p), "audit")
    print(result["cells"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("binary", "prior", "out"):
        p.add_argument(k, type=Path)
    p.add_argument("--audit", action="store_true")
    main(p.parse_args())
