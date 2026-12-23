"""Join path checks to CTL results and count prefix-controlled contrasts."""

import json
import sys
from collections import Counter
from pathlib import Path

from contrast import V, design, key, need
from replay232 import PIN

sys.path.insert(0, str(V / "v229"))
from recount229 import read, store, unpack

P = Path(__file__).parent


def export(paths, runs):
    d = design()
    need(
        paths["design"] == key(d) == PIN and paths["rows"].keys() == d.keys(), "design"
    )
    need(
        paths["solver"]
        == read((V / "v229/replication.json").read_bytes())["new"]["meta"]["solver"],
        "same solver",
    )
    with (P / "paths.jsonl").open("x") as f:
        for k, r in sorted(paths["rows"].items()):
            need(r["source"] == runs[k]["modes"]["both"]["sha"], "identical SMV")
            print(json.dumps([k, r], separators=(",", ":"), sort_keys=True), file=f)


def recount():
    d = design()
    need(key(d) == PIN, "expectations")
    q = unpack(V / "v230")
    prior = unpack(V / "v229")
    lines = (P / "paths.jsonl").read_bytes().splitlines()
    data = dict(map(read, lines))
    need(
        len(lines) == len(data) == 288
        and d.keys()
        == data.keys()
        == {k for k, (meta, _) in prior.items() if meta[0] == "two_writers"},
        "inventory",
    )
    totals = Counter()
    for k, c in d.items():
        actual = q[k][1]["both"]
        a = c["answers"]
        need(
            all(v == actual[n] for n, v in a.items() if n != "separate")
            and a["separate"]
            == (actual["via_y"] and actual["via_z"] and not actual["fork_y_z"]),
            k,
        )
        obs = data[k]["paths"]
        possible = {}
        votes = {}
        for ex, o in zip(c["paths"], obs, strict=True):
            need(
                all(
                    len(o[k]) == 64
                    for k in ("common", "at_c", "at_d", "full", "log", "cmd", "xml")
                ),
                "digests",
            )
            group = possible.setdefault(ex["first"], [])
            if group:
                need(
                    group[0]["at_c"] == o["at_c"]
                    and group[0]["common"] == o["common"]
                    and group[0]["at_d"] != o["at_d"],
                    "prefix contrast",
                )
                totals["paired_deletions"] += 1
            group.append(o)
            votes.setdefault(o["at_c"], set()).add(ex["receive"])
            totals["paths"] += 1
            totals["restored" if ex["receive"] else "skipped"] += 1
        need(
            len(votes) == len(possible)
            and any(len(v) == 2 for v in votes.values()) == a["fork_y_z"],
            "states",
        )
        totals["cases"] += 1
        totals["prefixes"] += len(votes)
        totals["shared_" + c["args"][0]] += a["fork_y_z"]
        totals["separate"] += a["separate"]
        totals["any"] += a["via_y"] and a["via_z"]
    return dict(totals)


if __name__ == "__main__":
    if "--record" in sys.argv:
        export(*[read(Path(p).read_bytes()) for p in sys.argv[1:3]])
        store(P / "summary.json", recount())
    result = recount()
    need(result == read((P / "summary.json").read_bytes()), "recount")
    print(result)
