"""Check public metadata and keep conditional examples out of before/after labels."""

import csv
import json
import sys
from datetime import date
from hashlib import sha256
from pathlib import Path

P = Path(__file__).resolve().parent
V = P.parent


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def read(p):
    def unique(rows):
        obj = dict(rows)
        need(len(obj) == len(rows), "duplicate")
        return obj

    return json.loads(p.read_bytes(), object_pairs_hook=unique)


def compare_record(observed, archived):
    return archived == {
        **{
            k: observed[k]
            for k in [
                "html_url",
                "created_at",
                "merged_at",
                "merge_commit_sha",
                "changed_files",
            ]
        },
        "base_sha": observed["base"]["sha"],
        "description_sha256": sha256(observed["body"].encode()).hexdigest(),
    }


def verify(rows):
    with (V / "v295/cases.csv").open() as f:
        old = list(csv.DictReader(f))
    pending = {r["id"]: r for r in old if r["scope"] == "pending"}
    need(
        len(old) == 11
        and set(pending) == set(rows) == {"attest", "quarkus", "docker-mailserver"},
        "pending group",
    )
    for k, r in rows.items():
        need(
            r["before"] == r["after"] == "unknown"
            and r["advisory"] in pending[k]["source"],
            k,
        )
    att = rows["attest"]
    [known] = [
        r
        for r in read(V.parent / "public-cases/registry/cases.json")["cases"]
        if r["id"] == "attest"
    ]
    need(
        att["relation"] == "linked_by_report"
        and att["pr"]["html_url"] in known["sources"]
        and att["pr"]["base_sha"] == known["parent"]
        and att["pr"]["merge_commit_sha"] == known["fix"]
        and att["pr"]["merged_at"][:10] == att["published_fix_date"],
        "documented fix",
    )
    need(
        att["conditional_result"] == "fork_excluded_by_required_equality"
        and "source_repository_gate" in att["documented_change"],
        "antecedent",
    )
    mail = rows["docker-mailserver"]
    diff = date.fromisoformat(mail["pr"]["merged_at"][:10]) - date.fromisoformat(
        mail["published_fix_date"]
    )
    need(
        diff.days == 2
        and mail["relation"] == "candidate_only"
        and mail["conditional_result"] is None,
        "candidate",
    )
    need(
        rows["quarkus"]["pr"] is None and rows["quarkus"]["relation"] == "no_link",
        "unlinked",
    )
    return diff.days


if __name__ == "__main__":
    ledger = read(P / "evidence.json")
    days = verify(ledger)
    if len(sys.argv) == 3:
        for k, file in zip(("attest", "docker-mailserver"), sys.argv[1:], strict=True):
            need(compare_record(read(Path(file)), ledger[k]["pr"]), k)
        print("two user-supplied public records matched")
    else:
        need(len(sys.argv) == 1, "expected zero or two local PR metadata files")
    print(
        "pending 3, linked 1, candidate 1 (date offset",
        days,
        "days), unlinked 1, new scored pairs 0",
    )
