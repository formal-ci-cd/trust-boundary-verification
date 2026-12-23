"""Retain contradictions and rejected origins outside the set of CTL answers."""

from collections import Counter
from pathlib import Path

from controls import design, encode, read, require, sha

P = Path(__file__).parent
PIN = "1c09caa1126c94fe93a6f513bed0e1674fc954249626ccc70a4e956baa589ece"


def compare(before, after):
    ref = design()
    require(sha(encode(ref)) == before["design"] == after["design"] == PIN, "registry")
    require(
        before["meta"]["solver"] == after["meta"]["solver"]
        and before["meta"]["binary"] != after["meta"]["binary"],
        "tools",
    )
    first, last = before["rows"], after["rows"]
    require(first.keys() == last.keys() == ref.keys(), "inventory")
    for case, r in last.items():
        a = first[case]
        if case in ("head-1-topic-main", "head-2-topic-main"):
            require(r["status"] == "empty" and "answers" not in r, case)
            if "head-1" in case:
                require(a["answers"]["mismatch"] and a["answers"]["received"], case)
            else:
                require(a["status"] == "empty", case)
            continue
        if case.startswith("repo-") and not case.endswith("-self"):
            require(
                r["status"] == "rejected"
                and "artifact-repository" in r["reason"]
                and "answers" not in r
                and a["answers"]["received"],
                case,
            )
            continue
        require(r["status"] == a["status"] == "measured", case)
        x = r["answers"]
        require(x["done"] and x["saved"] and not x.get("mismatch"), case)
        require(
            ("partial-workflow-run" in r["diagnostics"]) == (case == "partial"), case
        )
        if case.startswith("event-push-"):
            require(
                a["answers"]["phantom"]
                and not x["received"]
                and not x["succeeded"]
                and x["failed"],
                case,
            )
        elif case.startswith("permission-"):
            _, access, v = case.split("-")
            read_ok = access in ("read", "write") or (access == "omitted" and v == "1")
            write_ok = read_ok and access != "read"
            require((x["received"], x["write"]) == (read_ok, write_ok), case)
        else:
            require(x["received"] and x["write"], case)
        if case.startswith("head-1-") and case != "head-1-topic-topic":
            require(a["answers"]["mismatch"], case)
        if not case.startswith("event-push-"):
            require(
                {**a["answers"], "mismatch": False} == {**x, "mismatch": False}, case
            )
    print(
        "trials",
        len(ref),
        "distinct fixtures",
        len({sha(encode(x)) for x in ref.values()}),
    )
    for group in (first, last):
        print(Counter(r["status"] for r in group.values()))


if __name__ == "__main__":
    compare(*(read((P / (tag + ".json")).read_bytes()) for tag in ("before", "after")))
