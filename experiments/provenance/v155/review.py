"""Validate two independent human assessments; no workflow or model is loaded."""

import csv
import json
import sys
from collections import Counter
from pathlib import Path

from packet import COLUMNS, locked, stable
from reference155 import check, record

REQUIRED = {
    "yes": (
        "setting_evidence",
        "save_evidence",
        "receipt_evidence",
        "same_object_evidence",
    ),
    "no": ("setting_evidence", "blocker_evidence"),
    "unknown": ("note",),
    "out_of_scope": ("note",),
}


def load_sheet(path, units):
    out = {}
    reviewers = set()
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        check(reader.fieldnames == COLUMNS, "columns")
        for row in reader:
            check(None not in row and None not in row.values(), "row shape")
            row = {k: v.strip() for k, v in row.items()}
            item = row["item"]
            check(
                item not in out and units.get(item) == row["unit_hash"],
                "duplicate or wrong input",
            )
            if all(not row[x] for x in COLUMNS[2:]):
                out[item] = None
                continue
            verdict = row["label"]
            check(
                row["reviewer"] and row["prior_knowledge"] in ("yes", "no"),
                "missing disclosure",
            )
            reviewers.add(row["reviewer"].casefold())
            check(
                verdict in REQUIRED and all(row[x] for x in REQUIRED[verdict]),
                "missing evidence",
            )
            check(
                not (verdict == "yes" and row["blocker_evidence"]),
                "conflicting evidence",
            )
            out[item] = row
    check(out.keys() == units.keys() and len(reviewers) <= 1, "sheet coverage")
    return out, reviewers


def consensus(left, right):
    a, first = left
    b, second = right
    check(not first.intersection(second) and a.keys() == b.keys(), "independence")
    for item, r in a.items():
        s = b[item]
        if r is None or s is None:
            yield item, "pending"
        elif r["label"] != s["label"]:
            yield item, "disagreement"
        elif (
            r["label"] in ("yes", "no")
            and r["setting_evidence"] != s["setting_evidence"]
        ):
            yield item, "different_settings"
        elif "yes" in (r["prior_knowledge"], s["prior_knowledge"]):
            yield item, "nonblind"
        else:
            yield item, r["label"]


def review(folder, a, b):
    index = json.loads((folder / "private-index.json").read_text())
    units = {item: r["unit_hash"] for item, r in index.items()}
    check(
        len(units) == len(set(units.values())) == 23
        and stable(sorted(units.values()))
        == "3f2cc11b7d642d19dee8519ecbfecef1d803f87ee4aba7b7e9234080c48d9155",
        "packet",
    )
    for i, (item, uid) in enumerate(sorted(units.items()), 1):
        check(
            item == f"U{i:02d}" and uid == sorted(units.values())[i - 1], "item binding"
        )
    for item, row in index.items():
        check(
            units[item]
            == stable(
                {
                    field: row[field]
                    for field in ("repository", "revision", "ordered", "files")
                }
            ),
            "binding",
        )
        documents = folder / "inputs" / item
        order = json.loads((documents / "order.json").read_text())
        check(
            order == {"ordered": row["ordered"], "unit_hash": units[item]}, "direction"
        )
        check(
            {p.name for p in documents.iterdir()}
            == {"order.json", *[f + ".txt" for f in row["files"]]},
            "inventory",
        )
        for name, h in row["files"].items():
            locked(documents / (name + ".txt"), h)
    return dict(consensus(load_sheet(a, units), load_sheet(b, units)))


if __name__ == "__main__":
    packet, left, right, target = map(Path, sys.argv[1:])
    answers = review(packet, left, right)
    print(Counter(answers.values()))
    record(target, answers)
