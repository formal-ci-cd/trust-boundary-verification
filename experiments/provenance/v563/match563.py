"""Compare anonymous aggregates only; no workflow execution or trust queries."""

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from labels563 import D, digest, encode, groups, label, load_units, need, summary


def read(p):
    return json.loads(p.read_bytes())


def align(idx, rows, units, p, status):
    names = units[idx]["names"]
    if status["status"] == "rejected":
        return (
            "rejected",
            [
                Counter(rejected=sum(n is not None for j, i, n in (side or [])))
                for side in rows
            ],
            None,
        )
    need(
        status["status"] == "flat"
        and digest((p / "model.smv").read_bytes()) == status["model"],
        "binding",
    )
    ir = read(p / "model.smv.map.json")["ir"]
    mapped = [defaultdict(list), defaultdict(list)]
    for j in ir["jobs"]:
        side = j["run"]
        for step in j["steps"]:
            src = step["source"]
            filename, marker, loc = src.rpartition(":jobs.")
            m = re.fullmatch(r"([a-zA-Z_][a-zA-Z0-9_-]*)\.steps\[(\d+)\]", loc)
            if not marker or not m or Path(filename).name != Path(names[side]).name:
                continue
            for op in step["operations"]:
                if op["kind"] == ("Upload", "Download")[side]:
                    mapped[side][m.group(1), int(m.group(2))].append(op["name"])
    counts = [Counter(), Counter()]
    projected = [[], []]
    for k in range(2):
        for job, i, name in rows[k] or []:
            if name is None:
                continue
            got = mapped[k][job, i]
            state = (
                "unrepresented"
                if not got
                else "correct"
                if set(got) == {name}
                else "different"
            )
            counts[k][state] += 1
            for val in got:
                projected[k].append([job, i, val])
    if label(rows) not in ("overlap", "disjoint"):
        return "untested", counts, None
    if any(c["unrepresented"] for c in counts):
        return "unrepresented", counts, None
    match = label(projected)
    if match not in ("overlap", "disjoint"):
        return "unsupported", counts, None
    return match, counts, not any(c["different"] for c in counts)


def score(source, idx, w, arm="fixed"):
    units = load_units(idx)
    rows = read(source / "private.json")
    frozen = read(D / "label-counts.json")
    need(encode(summary(rows)) == encode(frozen), "registration")
    trial = read(w / f"{arm}-private.json")
    need(len(trial) == len(units) == len(rows), "roster")
    output = {
        "labels": frozen["digest"],
        "compiler": read(w / "profiles.json")["after"],
    }
    for name, block in groups(rows):
        pair = Counter()
        sites = [Counter(), Counter()]
        correct = 0
        start = 0 if name == "development" else 100
        for i, s in enumerate(block, start):
            d = w / f"{arm}-{i:03d}"
            if arm == "supplement" and i >= 100 and not d.exists():
                d = w / f"fixed-{i:03d}"
            for f, h in zip(units[i]["names"], units[i]["inputs"], strict=True):
                need(digest((d / Path(f).name).read_bytes()) == h, "input")
            result, counts, same = align(i, s, units, d, trial[i])
            expected = label(s)
            if expected in ("overlap", "disjoint"):
                pair[expected + "/" + result] += 1
                correct += int(same is True)
            for k in range(2):
                sites[k].update(counts[k])
        output[name] = {
            "pairs": dict(pair),
            "positions": list(map(dict, sites)),
            "full_name_match": correct,
        }
    return output


if __name__ == "__main__":
    for arm, fn in [
        ("fixed", "aggregate"),
        ("supplement", "supplement"),
        ("assumptions", "assumptions"),
    ]:
        data = score(*map(Path, sys.argv[1:]), arm)
        need(encode(data) == (D / (fn + ".json")).read_bytes(), "changes")
        print(arm, data["evaluation"]["pairs"])
