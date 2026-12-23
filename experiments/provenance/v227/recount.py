"""Check the proof gate and count answered queries without changing the timeout."""

import re
from pathlib import Path

from terminal import V, larger, plan, read, require

P = Path(__file__).parent


def recount():
    rows = read(P / "results.json")
    old = read(V / "v212/rows.json") | read(V / "v213/rows.json")
    ref = plan() | larger()
    require(ref.keys() == old.keys() == rows.keys() and len(ref) == 28, "membership")
    categories = {"all": [], "max": []}
    for k, r in rows.items():
        guard = r["guard"]
        require(
            guard["proved"] is True
            and guard["control"] == "inconclusive"
            and "unknown" not in guard
            and guard["source"] == old[k]["probes"]["queries"]
            and old[k]["support"]["status"] == "ok",
            k,
        )
        require(set(r["answers"]) == set("5678"), k)
        for i, x in r["answers"].items():
            expect = ref[k]["expected"][int(i) - 1]
            require(
                x["status"] == "ok"
                and x["answers"] == [expect]
                and not x["timeout"]
                and x["exit"] == 0
                and 0 < x["ms"] <= 1000 * x["limit"]
                and x["limit"] <= 14400,
                k,
            )
            require(
                all(
                    re.fullmatch("[0-9a-f]{64}", s)
                    for s in (x["log"], x["probe"], guard["log"], guard["proof"])
                ),
                "digest",
            )
            for mode in ("all", "coi"):
                if old[k][mode]["status"] == "ok":
                    require(old[k][mode]["answers"][int(i) - 1] == expect, "baseline")
            categories["all"].append(x)
            if k.startswith("31-"):
                categories["max"].append(x)
    return {
        tag: {
            "n": len(v),
            "under900": sum(t["ms"] <= 900000 for t in v),
            "max_seconds": max(t["ms"] for t in v) / 1000,
            "max_mib": round(max(t["rss"] for t in v) / 2**20, 1),
        }
        for tag, v in categories.items()
    }


if __name__ == "__main__":
    print(recount())
