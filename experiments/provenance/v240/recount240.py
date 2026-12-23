"""Validate the 12 grouped COI decisions and compare only completed pairs."""

import sys
from pathlib import Path
from statistics import median

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v213"), str(V / "v212")]
from measure212 import read, require
from wider import larger

P = Path(__file__).parent


def recount(root=None):
    plan = read(P / "plan.json")
    results = read(P / "results.json")
    gates = read(P / "gates-ms.json")
    reference = read(V / "v213/rows.json")
    singles = read(V / "v227/results.json")
    wanted = {k: r["expected"] for k, r in larger().items() if r["args"][0] >= 24}
    require(gates.keys() == wanted.keys() and len(wanted) == 6, "inputs")
    require(
        plan.keys()
        == results.keys()
        == {k + "-coi-" + m for k in wanted for m in ["reduced", "original"]},
        "runs",
    )
    if root:
        require(
            plan == read(root / "plan.json") and results == read(root / "results.json"),
            "raw",
        )
        require(
            gates == {k: read(root / k / "proof.json")["elapsed_ms"] for k in gates},
            "guard time",
        )
    times = []
    for k, expected in wanted.items():
        src = k + "-coi-original"
        dst = k + "-coi-reduced"
        old = reference[k]
        require(
            old["support"]["status"] == "ok" and old["coi"]["status"] == "timeout",
            "support",
        )
        require(singles[k]["guard"]["proved"] and 0 < gates[k] < 120000, "proof")
        for label in (src, dst):
            item = results[label]
            require(
                item["original"] == old["probes"]["queries"] == plan[label]["source"]
                and item["probe"] == plan[label]["text"],
                "identity",
            )
            require(
                item["status"] == "ok"
                and item["exit"] == 0
                and item["forward"]
                and item["mode"] == "coi"
                and 0 < item["ms"] < 10800000,
                "trial",
            )
            require(
                item["answers"]
                == item["expected"]
                == plan[label]["answers"]
                == expected,
                "answer",
            )
        require(
            results[src]["probe"] == results[src]["original"]
            and plan[src]["tags"][:5] == plan[dst]["tags"][:5],
            "unchanged",
        )
        for i in range(5, 9):
            r = singles[k]["answers"][str(i)]
            require(
                r["formula"] == plan[dst]["tags"][i]
                and r["answers"] == [expected[i - 1]],
                "individual",
            )
        times.append((results[src]["ms"], results[dst]["ms"], gates[k]))
    ratios = [a / b for a, b, _ in times]
    return {
        "pairs": len(times),
        "questions": sum(len(e) for e in wanted.values()),
        "under900": [
            sum(a <= 900000 for a, b, g in times),
            sum(b <= 900000 for a, b, g in times),
            sum(b + g <= 900000 for a, b, g in times),
        ],
        "min_median_max": [
            round(x, 3) for x in (min(ratios), median(ratios), max(ratios))
        ],
        "median_with_gate": round(median(a / (b + g) for a, b, g in times), 3),
    }


if __name__ == "__main__":
    print(recount(Path(sys.argv[1]) if len(sys.argv) > 1 else None))
