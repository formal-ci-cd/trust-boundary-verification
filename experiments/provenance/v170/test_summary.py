from copy import deepcopy
from pathlib import Path

from summary import LIMITS, PIN, join, need, parse


def main():
    # Fake values for counting tests only, never emitted as measurements.
    base = parse(Path(__file__).resolve().parents[1] / "v159/results.json")
    ids = sorted(k for k, r in base["rows"].items() if r["full"]["status"] == "timeout")
    rows = {}
    for i, k in enumerate(ids):
        prior = base["rows"][k]
        a = {
            "mode": "full",
            "ms": 20,
            "rss": 1,
            "answer": prior["expected"],
            "status": "ok",
        }
        b = dict(a, mode="coi", ms=10)
        seq = [a, b, b, a] if i < 3 else [b, a, a, b]
        rows[k] = {
            "expected": prior["expected"],
            "model": prior["model"],
            "runs": [dict(x) for x in seq],
        }
    data = {"solver": base["solver"], "prior": PIN, "limits": LIMITS, "rows": rows}
    need(set(join(data, base)["median"].values()) == {2}, "normal")
    for bad in ["timeout", "mismatch"]:
        changed = deepcopy(data)
        x = changed["rows"][ids[0]]["runs"][1]
        if bad == "timeout":
            x.update(status="timeout", answer="unknown")
        else:
            x["answer"] = "0000"
        r = join(changed, base)
        need(
            len(r["table"][ids[0]]) == 1
            and len(r["mismatch"]) + len(r["invalid_or_timeout"]) == 1,
            bad,
        )
    for bad in ["skip", "repeat", "order", "model"]:
        changed = deepcopy(data)
        x = changed["rows"][ids[0]]
        if bad == "skip":
            x["runs"].pop()
        if bad == "repeat":
            x["runs"].append(x["runs"][0])
        if bad == "order":
            x["runs"][0]["mode"] = "coi"
        if bad == "model":
            x["model"] = "wrong"
        try:
            join(changed, base)
        except ValueError:
            continue
        raise ValueError(bad)
    print("7 checks passed")


if __name__ == "__main__":
    main()
