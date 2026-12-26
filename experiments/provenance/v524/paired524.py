"""One auditable row per matched sender, retaining censoring and the recovered direct result."""

import csv
import gzip
import json
import sys
from pathlib import Path

V = Path(__file__).resolve().parents[1]
ARMS = ["base", "read", "skip"]


def require(ok, tag):
    if not ok:
        raise ValueError(tag)


def unique(items):
    d = dict(items)
    require(len(d) == len(items), "duplicate key")
    return d


def read(path):
    raw = (V / path).read_bytes()
    return json.loads(
        gzip.decompress(raw) if path.endswith(".gz") else raw, object_pairs_hook=unique
    )


def pair(v, parts=("pilot", "rest")):
    rows = {}
    for g in parts:
        doc = read(f"v{v}/{g}.json.gz")["rows"]
        require(rows.keys().isdisjoint(doc.keys()), g)
        rows.update(doc)
    return rows


def arm_values(name, a, record, inverse):
    tag = f"{name}-{a}"
    hit = record["positive"]
    require(
        not record["exit"]
        and not record["timeout"]
        and "unknown" not in record
        and len(hit) == 7
        and all(type(x) is bool for x in hit.values()),
        tag,
    )
    require(
        not inverse["exit"]
        and not inverse["timeout"]
        and not inverse["issues"]
        and inverse["loads"] == inverse["rejections"] == 1
        and not inverse["accepted"],
        tag,
    )
    return [
        int(hit[q])
        for q in (
            "no_pr_artifact_boundary",
            "no_failure_receipt",
            "no_success_receipt",
            "no_a_gain",
            "no_a_plain",
        )
    ]


def table():
    controls = pair(524)
    witness = pair(525)
    inverse = pair(529)
    direct = pair(519)
    short = pair(521, ("ten", "large"))
    more = read("v522/results.json")["rows"]
    last = read("v527/results.json.gz")["rows"]
    failed = {n for n, r in direct.items() if r.get("unknown") == "timeout"}
    require(
        not more.keys() & last.keys() and more.keys() | last.keys() == failed, "retries"
    )
    require(
        direct.keys() == short.keys() == witness.keys() and len(direct) == 634, "cohort"
    )
    require(
        controls.keys() == inverse.keys() == {f"{n}-{a}" for n in direct for a in ARMS},
        "arms",
    )
    for n, x in sorted(direct.items()):
        k, mode = n.split("-")
        e = [int(c, 16) for c in k]
        require(len(e) == 4 and mode in ("free", "always"), n)
        first = "timeout" if n in failed else "complete"
        if n in failed:
            require("positive" not in x and (x["timeout"] or x["exit"]), n)
        round_id, r = (
            (522, more[n]) if n in more else (527, last[n]) if n in last else (519, x)
        )
        y = short[n]
        require(
            all(x[q] == y[q] == r[q] for q in ("model", "mapping", "raw", "inputs")), n
        )
        require(
            "unknown" not in r
            and "unknown" not in y
            and not r["exit"]
            and not r["timeout"]
            and r["positive"] == y["positive"]
            and len(r["positive"]) == 648,
            n,
        )
        require(controls[n + "-base"]["raw"] == x["raw"], n)
        data = []
        owners = []
        for a in ARMS:
            tag = n + "-" + a
            inv = inverse[tag]
            branch = witness[n]["branches"][a]
            require(
                inv["seed"] == branch["cert"][0]
                and inv["control"] == branch["control"]
                and controls[tag]["raw"] == branch["model"],
                tag,
            )
            data.extend(arm_values(n, a, controls[tag], inv))
            terminal = {}
            for delta in branch["tail"]:
                terminal.update(delta)
            receipts = [
                j
                for j in range(9)
                if terminal[f"object_receipt_{j + 9}_pr_restored"] == "TRUE"
            ]
            require(len(receipts) <= 1, n)
            owners.append(
                (
                    ["a"]
                    + [f"b{i}" for i in range(1, 5)]
                    + [f"c{i}" for i in range(1, 5)]
                )[receipts[0]]
                if receipts
                else "-"
            )
        require(owners[0] == owners[1] != "-" and owners[2] == "-", n)
        require(
            len(y["stages"]) == 2
            and all(not t["exit"] and not t["timeout"] for t in y["stages"]),
            n,
        )
        yield [
            n,
            *[
                "+".join(["a"] + [f"b{j + 1}" for j in range(4) if edge >> j & 1])
                for edge in e
            ],
            *data,
            *owners,
            first,
            round_id,
            r["positive"].count("1"),
            f"{x['elapsed_ms'] / 1000:.3f}",
            f"{r['elapsed_ms'] / 1000:.3f}",
            f"{sum(t['elapsed_ms'] for t in y['stages']) / 1000:.3f}",
            r["model"],
        ]


if __name__ == "__main__":
    writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
    writer.writerow(
        [
            "case",
            *[f"c{i}_needs" for i in range(1, 5)],
            *[
                f"{a}_{field}"
                for a in ARMS
                for field in (
                    "gain",
                    "failure_receipt",
                    "success_receipt",
                    "a_gain",
                    "a_plain",
                )
            ],
            *[f"{a}_trace_owner" for a in ARMS],
            "first_status",
            "direct_round",
            "positive_of_648",
            "first_seconds",
            "direct_seconds",
            "filtered_seconds",
            "probe_sha256",
        ]
    )
    writer.writerows(table())
