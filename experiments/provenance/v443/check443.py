"""Check the published observations without requiring local scanners or raw logs."""

from collections import Counter

from compare443 import (
    PACK,
    PAIRS,
    PIN,
    TOOLS,
    VERSION,
    ZIZMOR,
    D,
    V,
    differences,
    need,
    read,
    registered,
)


def check():
    meta = registered()
    obj = read((D / "result.json").read_bytes())
    ref = read((V / "v356/scanners.json").read_bytes())["rules"]
    need(
        obj["panel"] == PIN
        and obj["status"] == "complete"
        and obj["rules"] == ref
        and obj["codeql"] == VERSION
        and obj["zizmor"] == ZIZMOR
        and obj["pack"] == PACK,
        "tools",
    )
    rows = obj["records"]
    need(
        rows.keys() == meta.keys()
        and obj["changed_order"]
        == ["count", "rule_and_file", "rule_file_and_line_span"],
        "rows",
    )
    for k, r in rows.items():
        need(
            r["scanner"] == meta[k]["scanner"]
            and set(r["sarif_sha256"]) == set(r["alerts"]) == set(TOOLS)
            and all(len(bytes.fromhex(p)) == 32 for p in r["sarif_sha256"].values()),
            k,
        )
    for t in TOOLS:
        alerts = [r["alerts"][t] for r in rows.values()]
        counts = Counter(rule for group in alerts for rule, _ in group)
        need(
            counts
            == (
                {"zizmor/dangerous-triggers": 4, "zizmor/unpinned-uses": 14}
                if t == "zizmor"
                else {}
            ),
            "alerts",
        )
        need(
            obj["totals"][t]
            == {
                "complete": 4,
                "with_alert": sum(map(bool, alerts)),
                "alerts": sum(counts.values()),
                "rules": dict(counts),
            },
            t,
        )
    for pair, record, size in zip(PAIRS, obj["contrasts"], [8, 2], strict=True):
        a, b = pair
        changed = sorted(set(meta[a]["positive"]) ^ set(meta[b]["positive"]))
        need(
            record["pair"] == [a, b]
            and record["changed_model_queries"] == changed
            and len(changed) == size,
            pair,
        )
        for t in TOOLS:
            need(
                differences(rows[a]["alerts"][t], rows[b]["alerts"][t])
                == record["changed"][t]
                == [0, 0, 0],
                t,
            )
        print(a, b, len(changed), "of 43 queries changed, no warning change")


if __name__ == "__main__":
    check()
