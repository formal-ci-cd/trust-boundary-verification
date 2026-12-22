"""Reconcile three explanation methods. Count only full, paired witnesses."""

import sys
from collections import Counter
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v196"))
from replay196 import SIZES, design, need, read


def compare(meta):
    summaries = {}
    for group in ["short", "long"]:
        plan = design(SIZES[group])
        data = {i: read(V / f"v{i}/{group}.json") for i in [196, 197, 199]}
        need(all(d.keys() == plan.keys() for d in data.values()), "panel")
        counters = {i: Counter() for i in data}
        for k, r in plan.items():
            n = r["args"][2]
            goal = r["expected"][-1]
            need(len({data[i][k]["probe"] for i in data}) == 1, "shared model")
            if meta:
                need(meta[group][k]["probe"] == data[196][k]["probe"], "mapping")
            for i, d in data.items():
                o = d[k]
                c = counters[i]
                need(
                    o["verdicts"] == [goal, goal] if i == 199 else o["branch"] == goal,
                    "CTL",
                )
                c["total"] += 1
                c["branch"] += goal
                if not goal:
                    need("evidence" not in o and "unknown" not in o, "vacuous")
                    continue
                if "unknown" in o:
                    need(
                        "evidence" not in o
                        and o["unknown"] == "ValueError('timeout or error')"
                        and o["alt"][0] >= 600000,
                        "unconfirmed",
                    )
                    c["alt_timeout"] += 1
                    continue
                e = o["evidence"]
                if i == 199:
                    ids = e["ends"]
                    need(e["lengths"] == [n + 8, n + 8], "pair length")
                    need(e["point"] == 4, "checkpoint")
                else:
                    ids = [x["object"] for x in e["receipts"]]
                    need(
                        e["length"] == n + 8
                        and e["checkpoint"] == 4
                        and e["first_difference"]
                        == (6 + n if r["args"][1] == "source" else 6),
                        "sequence",
                    )
                need(
                    set(ids) == {"object_0", "object_1"} and e["width"] == 73 + n * 4,
                    "generation or width",
                )
                c["confirmed"] += 1
        summaries[group] = counters
    race = read(V / "v199/race.json")
    need(len(race) == 24 and sum("evidence" in r for r in race.values()) == 12, "race")
    need(
        all(
            x["verdicts"] == ["evidence" in x] * 2 and "unknown" not in x
            for x in race.values()
        ),
        "ordering verdicts",
    )
    need(
        all(not x["evidence"]["same_actors"] for x in race.values() if "evidence" in x),
        "order change",
    )
    return summaries


if __name__ == "__main__":
    tables = (
        {k: read(Path(n)) for k, n in zip(["short", "long"], sys.argv[1:], strict=True)}
        if len(sys.argv) > 1
        else {}
    )
    print(compare(tables))
