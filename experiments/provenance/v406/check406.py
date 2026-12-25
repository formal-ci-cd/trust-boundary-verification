"""Check denominator identities and the reclassification of first refusal diagnostics."""

import json
from collections import Counter
from pathlib import Path

D = Path(__file__).resolve().parent


def need(ok):
    if not ok:
        raise ValueError("inventory")


def main():
    result, prev, totals = [
        json.loads(p.read_bytes())
        for p in (
            D / "refined.json",
            D / "inventory.json",
            D.parent / "v404/totals.json",
        )
    ]
    for k, v in (("compiler", "current"), ("solver", "solver")):
        need(result[k] == prev[k] == totals[v])
    a = result["counts"]
    check = a["all"]
    for key in check:
        need(Counter(a["dev"][key]) + Counter(a["confirm"][key]) == check[key])
    for group, row in a.items():
        for key, values in row.items():
            earlier = prev["counts"][group][key]
            if key in ("refused_roots", "refused_with_artifact"):
                legacy = Counter()
                for issue, n in values.items():
                    legacy[
                        "matrix other"
                        if issue in ("matrix caller", "matrix selection grammar")
                        else issue
                    ] += n
                need(legacy == earlier)
            else:
                need(values == earlier)
        c = row["coverage"]
        need(c["root"] == (1000 if group == "all" else 500))
        need(c["refused in all"] == sum(row["refused_roots"].values()))
        need(c["refused"] == sum(row["refused_with_artifact"].values()))
        need(
            c["with Artifact"]
            == sum(row["known_roles"].values())
            == c["complete"] + sum(row["combinations"].values())
        )
        for k in ("complete", "partial", "missing", "refused"):
            need(
                c[k]
                == row["gap_and_coverage"].get(k, 0)
                + row["no_ref_gap_and_coverage"].get(k, 0)
                == sum(
                    n
                    for s, n in row["role_and_coverage"].items()
                    if s.endswith("/" + k)
                )
            )
    roles = totals["details"]["after-roles"]
    need(
        {
            k.replace("/refused", "/rejected"): n
            for k, n in check["role_and_coverage"].items()
        }
        == roles
    )
    need(
        check["locations"]["mapped"] == 675 and sum(check["locations"].values()) == 825
    )
    need(check["locations"]["rejected"] == 83 and check["locations"]["composite"] == 29)
    need(
        check["coverage"]["complete"] == 221
        and check["coverage"]["with Artifact"] == 272
    )
    print("1,000 roots; 272 Artifact roots; 94 with both roles; 825 known sites")


if __name__ == "__main__":
    main()
