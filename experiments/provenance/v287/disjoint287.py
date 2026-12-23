"""Independently recover one-line edits from actual bytes, not pair labels."""

import json
import sys
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v203"))
from prepare203 import digest, frozen, need, read, series


def records():
    s = read((V / "v203/signatures.json").read_bytes())
    lines = (V / "v283/answers.jsonl").read_bytes().splitlines()
    ans = {}
    for line in lines[1:]:
        key, aggregate, *rows = json.loads(line)
        need(
            key not in ans
            and all(len(x) == 15 and set(x) <= {"0", "1"} for x in [aggregate, *rows]),
            key,
        )
        cols = tuple(map("".join, zip(*rows, strict=True)))
        need(any(x == "1" for x in cols[1]) == (aggregate[1] == "1"), key)
        ans[key] = {
            "save": cols[0],
            "target": cols[1],
            "write": cols[2],
            "any": aggregate[1],
            "fork": cols[6],
            "initial": cols[13],
        }
    registry = {}
    alerts = {}
    bodies = {}
    for key, files in series():
        a, b = files["source.yml"], files["reader.yml"]
        registry[key] = {
            "hashes": {"source.yml": digest(a), "reader.yml": digest(b)},
            "scanner": digest(a + b"\0" + b)[:16],
        }
        if key not in ans:
            need(key.startswith("v186-"), key)
            continue
        sig = s["signature_by_pair"][key]
        alert = s["signatures"][sig]
        need(
            sig == digest(json.dumps(alert, sort_keys=True).encode())[:16], "signature"
        )
        need(not alert["default"] and not alert["broad"] and alert["zizmor"], "panel")
        alerts[key] = alert
        bodies[key] = (a, b)
    need(
        not s["failed"]
        and digest(frozen(registry))
        == s["registry"]
        == "1f4f85cf8c5a8b0f32bc18653f978dfdd319732c063f64c8b051cc92fb95f651",
        "registry",
    )
    need(
        len(set(bodies.values())) == len(ans) == len(bodies) == 1512
        and alerts.keys() == ans.keys(),
        "pair identity",
    )
    return ans, alerts, bodies


def comparisons(ans, alerts, bodies):
    windows = defaultdict(list)
    for k, (a, b) in bodies.items():
        lines = a.splitlines(keepends=True) + [None] + b.splitlines(keepends=True)
        for j, l in enumerate(lines):
            if l:
                windows[(j, tuple(lines[:j] + lines[j + 1 :]))].append((k, l))
    result = defaultdict(Counter)
    reuse = Counter()
    disjoint = set()
    edits = defaultdict(dict)
    for candidates in windows.values():
        for (k, l), (t, r) in combinations(candidates, 2):
            need(
                l != r and len(ans[k]["target"]) == len(ans[t]["target"]), "masked row"
            )
            reuse.update([k, t])
            count = str(len(ans[k]["target"]))
            labels = ["all", count]
            if {l.strip(), r.strip()} == {
                b"continue-on-error: true",
                b"continue-on-error: false",
            }:
                sk, st = k.split("-")[0], t.split("-")[0]
                if sk[:-1] == st[:-1] and {sk[-1], st[-1]} == {"K", "R"}:
                    need(
                        k not in disjoint
                        and t not in disjoint
                        and bodies[k][1] == bodies[t][1],
                        "reused pair",
                    )
                    disjoint.update([k, t])
                    labels += ["last", "last_" + count, "last_" + k.split("-")[1]]
            diff = {x for x in ans[k] if ans[k][x] != ans[t][x]}
            events = diff.copy()
            if "target" in diff and "any" not in diff:
                events.add("target_only_vs_any")
            if diff == {"fork"}:
                events.add("fork_only")
            if "last" in labels:
                edit = tuple(sorted([bodies[k][0], bodies[t][0]]))
                reader = bodies[k][1]
                need(reader not in edits[edit], "duplicate reader")
                edits[edit][reader] = events
            for tag in labels:
                c = result[tag]
                c["pairs"] += 1
                c["same_alerts"] += alerts[k] == alerts[t]
                for metric in events:
                    c[metric] += 1
                    c[metric + "_same_alerts"] += alerts[k] == alerts[t]
    need(result["last"]["pairs"] == 252 and len(disjoint) == 504, "last")
    for count in ["3", "4"]:
        prior = read((V / "v273/summary.json").read_bytes())[count]["contrasts"]
        for key in (
            "pairs",
            "any",
            "target",
            "target_only_vs_any",
            "fork",
            "fork_only",
            "initial",
            "save",
            "write",
        ):
            for suffix in ["", "_same_alerts"] if key != "pairs" else [""]:
                need(
                    result[count][key + suffix] == prior.get(key + suffix, 0),
                    (count, key, suffix),
                )
    inventory = {}
    for tag, keys in [("all", bodies.keys()), ("last", disjoint)]:
        inventory[tag] = {
            "inputs": len(keys),
            "sources": len({bodies[k][0] for k in keys}),
            "readers": len({bodies[k][1] for k in keys}),
        }
    inventory["reuse"] = {str(n): c for n, c in Counter(reuse.values()).items()}
    need(len(edits) == 42 and all(len(v) == 6 for v in edits.values()), "crossing")
    grouped = Counter()
    for values in edits.values():
        grouped.update(set.union(*values.values()))
    return {"inventory": inventory, "counts": dict(result), "per_edit": dict(grouped)}


if __name__ == "__main__":
    path = Path(__file__).with_name("summary.json")
    data = comparisons(*records())
    per_edit = data.pop("per_edit")
    extra = path.with_name("per-edit.json")
    if "--save" in sys.argv:
        with path.open("xb") as f:
            f.write(frozen(data))
    need(read(path.read_bytes()) == data, "summary")
    if "--save" in sys.argv or "--group" in sys.argv:
        with extra.open("xb") as f:
            f.write(frozen(per_edit))
    need(per_edit == read(extra.read_bytes()), "edits")
    print(data["inventory"], data["counts"]["last"], per_edit)
