"""Join the two published tables. Never replace the short trial's censored times."""

import hashlib
import json
from pathlib import Path

from retry import LIMIT, PIN


def parse(path):
    def unique(items):
        d = dict(items)
        if len(d) != len(items):
            raise ValueError("duplicate row")
        return d

    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def require(cond, label):
    if not cond:
        raise ValueError(label)


def compare(old, additional):
    require(
        old["limit"] == 900
        and additional["limit"] == LIMIT
        and old["solver"] == additional["solver"],
        "solver/timeout",
    )
    rows = old["rows"]
    require(len(rows) == 132, "size")
    missing = {k for k, x in rows.items() if x["full"]["status"] == "timeout"}
    require(len(missing) == 5 and missing == additional["rows"].keys(), "retry set")
    answers = []
    for key, v in rows.items():
        require(v["coi"]["status"] == "ok" and v["totality"] == "total", key)
        if key in missing:
            again = additional["rows"][key]
            require(
                again["model"] == v["model"]
                and again["coi"] == v["coi"]["answer"]
                and again["expected"] == v["expected"],
                key,
            )
            f = again["full"]
            print(
                key, round(f["ms"] / 1000, 2), round(f["rss"] / 2**20, 2), f["answer"]
            )
        else:
            f = v["full"]
        require(
            f["status"] == "ok"
            and f["answer"] == v["expected"] == v["coi"]["answer"]
            and f["answer"] in ["0000", "1000", "1100", "1110", "1111"],
            key,
        )
        answers.append(f["answer"])
    return [sum(a[j] == "1" for a in answers) for j in range(4)]


if __name__ == "__main__":
    parent = Path(__file__).resolve().parent
    p = parent.parent / "v159/results.json"
    extra = parse(parent / "results.json")
    require(
        hashlib.sha256(p.read_bytes()).hexdigest() == PIN == extra["pin"],
        "previous hash",
    )
    print("132 paired results. Reachable by stage:", compare(parse(p), extra))
