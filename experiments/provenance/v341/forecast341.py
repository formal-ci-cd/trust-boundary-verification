"""Freeze inputs and integer forecasts without accessing new state-count measurements."""

import json
import sys
from collections import Counter
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v334"), str(V / "v316"), str(V / "v333")]
from count333 import pc_count
from design334 import registry as small
from scale316 import PIN, frozen, read, require, sha
from scale316 import registry as large


def forecast():
    a, b = small(), large()
    s = read((V / "v334/results.json").read_bytes())
    t = read((V / "v329/checks.json").read_bytes())["pairs"]
    prior = read((V / "v289/summary.json").read_bytes())
    prev = read((V / "v332/interim.json").read_bytes())
    require(
        s["pin"] == sha(frozen(a)) and prev["pin"] == sha(frozen(b)) == PIN,
        "source registries",
    )
    require(s["stamp"][1] == prev["tools"][1], "solver")
    rows = {}

    def add(k, r, h, edges, kind, pool, model, mapping, order):
        units = pc_count(h, edges)
        even = "wide" if not edges else "chain" if units == 1 + 3 * h else "dag"
        old = f"{h + 1:02d}-{even}-{kind}"
        overlap = old if old in prior else None
        subset = "overlap" if overlap else "other-dag" if even == "dag" else "size"
        rows[k] = {
            "pool": pool,
            "h": h,
            "kind": kind,
            "edges": edges,
            "hashes": r["hashes"],
            "model": model,
            "mapping": mapping,
            "order": order,
            "prior": overlap,
            "group": subset,
            "pc": str(units),
            "states": str(3240 * units + {"K": 1440, "R": 1620}[kind]),
            "diameter": 12 + 3 * h,
        }

    for k, r in a.items():
        if r["mode"] == "normal":
            x = s["rows"][k]
            add(
                k, r, r["h"], r["edges"], r["kind"], "small", x["model"], x["map"], None
            )
    for k, r in b.items():
        n, chain, kind = r["args"]
        edges = [(i, i + 1) for i in range(n - 2)] if chain else []
        add(k, r, n - 1, edges, kind, "large", *t[k], prev["rows"][k]["order"])
    require(
        Counter(r["pool"] for r in rows.values()) == {"small": 26, "large": 20},
        "trial groups",
    )
    require(
        Counter(r["group"] for r in rows.values())
        == {"overlap": 16, "other-dag": 8, "size": 22},
        "prior",
    )
    return {"solver": s["stamp"][1], "rows": rows}


if __name__ == "__main__":
    print(json.dumps(forecast(), indent=2, sort_keys=True))
