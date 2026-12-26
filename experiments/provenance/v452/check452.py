"""Cross-check exact masks from another derivation, then refine the old answer classes."""

import json
from collections import Counter, defaultdict
from itertools import product

from design452 import (
    D, GROUPS, PHASES, design431, design442, encode, sha, snapshot,
)

PINS = {
    "v431": "1809633efbd56095994b6069a93e2a3772b964fb50f1576233606da019813733",
    "v442": "b92998a9ffba0a4b1694ddaa727c1bbf6edd98f8de4f6239075f4f25ff84f116",
}
PIN = "c87c20706a41226ba1c6f9e1ef56563c5ea80b560d63e6c1b77b8b375cf61e81"


def need(ok, issue):
    if not ok:
        raise ValueError(issue)


def serial(args, entries):
    for t, events, live, jobs in design431.histories(*args):
        for i, event in enumerate(events):
            if event != "save":
                continue
            bit = 4 if i != live or jobs == "--" else 1 if t == "0" and "w" in jobs else 2
            entries[i, "saved"][t, events[:i + 1]] |= bit
            if live == i:
                entries[i, "sent"][t, events] |= bit


def parallel(args, entries):
    order, modes, split, delete, fixed, reader, token = args
    for (i, phase), states in design442.graph(*args[:5], "main").items():
        for state, continuations in enumerate(states):
            for live, status in continuations:
                for t in ("01" if token == "u" else token):
                    jobs = [
                        "-" if g not in (status, "A") else r if fixed == "1" else r + "-"
                        for g, r in zip(reader[:2], reader[2:], strict=True)
                    ]
                    for left, right in product(*jobs):
                        if live != i or left + right == "--":
                            bit = 4
                        elif "w" in (left, right) and (i == 0 or t == "0"):
                            bit = 1
                        else:
                            bit = 2
                        entries[i, phase][t, state] |= bit


def check_row(group, args, row, old):
    entries = defaultdict(lambda: defaultdict(int))
    (serial if group == "v431" else parallel)(args, entries)
    for i, phases in enumerate(row):
        for phase, bits in phases.items():
            masks = entries[i, phase]
            expected = {n for n, v in enumerate(bits) if v == "1"}
            need(expected == set(masks.values()), (args, i, phase))
            base = f"no_delivery_object_{i}_{phase}"
            initial = defaultdict(int)
            for (token, _), mask in masks.items():
                initial[token] |= mask
            need(old[base] == bool(expected) and old[base + "_entry_stuck"] == (0 in expected)
                 and old[base + "_same_initial"] == any((x & 3) == 3 for x in initial.values()),
                 (args, base))
            for n, name in enumerate(("gain", "plain", "both_received", "missing",
                                      "gain_missing", "plain_missing", "three"), 1):
                need(old[base + "_entry_" + name] == any((m & n) == n for m in expected),
                     (args, base, name))


def stats(classes):
    def pairs(n):
        return n * (n - 1) // 2

    before = sum(pairs(sum(c.values())) for c in classes.values())
    after = sum(pairs(n) for c in classes.values() for n in c.values())
    return {
        "old_classes": len(classes),
        "exact_only_classes": len(set().union(*(c.keys() for c in classes.values()))),
        "split_classes": sum(len(c) > 1 for c in classes.values()),
        "refined_classes": sum(map(len, classes.values())),
        "equal_pairs": before,
        "newly_distinguished_pairs": before - after,
    }


def compare_split(panel):
    counts = Counter()
    for args, (old, new) in panel.items():
        order, modes, split, delete, fixed, reader, token = args
        if split == "1":
            continue
        prev, nxt = panel[order, modes, "1", delete, fixed, reader, token]
        counts["pairs"] += 1
        counts["old_difference"] += old != prev
        counts["combined_difference"] += old != prev or new != nxt
        if old == prev and new != nxt:
            counts["additional"] += 1
            counts[f"{order}-{modes}-delete{delete}-fixed{fixed}"] += 1
            for x, y in zip(new, nxt, strict=True):
                for j, phase in enumerate(PHASES):
                    counts[phase + "_positions"] += x[j] != y[j]
    return dict(counts)


def examples(group, panel, generator):
    if group == "v431":
        left = ("NZp", "0", "0", "0", "SF", "rr", "0")
        right = (*left[:4], "SZ", *left[5:])
    else:
        left = ("free", "NR", "0", "0", "1", "SFrw", "0")
        right = (*left[:2], "1", *left[3:])
    a, b = generator.inputs(*left), generator.inputs(*right)
    if group == "v431":
        need(a["reader.yml"].replace(b"github.event.workflow_run.conclusion == 'failure'",
                                      b"false") == b["reader.yml"], "reader")
        a["reader.yml"] = b["reader.yml"]
    else:
        cfg = json.loads(a["settings.json"])
        need(cfg["split_artifact_overwrite"] is False, "atomic")
        cfg["split_artifact_overwrite"] = True
        a["settings.json"] = encode(cfg)
    need(a == b and panel[left][0] == panel[right][0] and panel[left][1] != panel[right][1],
         "example")
    return {generator.key(*x): panel[x][1] for x in (left, right)}


def initial_example(panel):
    left = ("NNA", "1", "0", "0", "SF", "rw", "u")
    right = (*left[:5], "ww", "u")
    a, b = design431.inputs(*left), design431.inputs(*right)
    a["reader.yml"] = a["reader.yml"].replace(b"contents: read", b"contents: write", 1)
    need(a == b and panel[left][1][2] == panel[right][1][2], "same exact sets")
    prop = "no_delivery_object_2_saved_same_initial"
    need(design431.predict(*left)[prop] and not design431.predict(*right)[prop], prop)


def audit():
    raw = (D / "expected.json").read_bytes()
    need(sha(raw) == PIN and encode(snapshot()) == raw, "exact registration")
    frozen = json.loads(raw)
    report = {}
    for group, generator in GROUPS.items():
        data = (D.parent / group / "expected.json").read_bytes()
        need(sha(data) == PINS[group], group)
        prior = json.loads(data)
        whole, positions, panel = defaultdict(Counter), defaultdict(Counter), {}
        for args in generator.settings():
            k = generator.key(*args)
            q = generator.predict(*args)
            files, expected, _ = prior[k]
            need(sha(encode(q)) == expected and
                 {n: sha(v) for n, v in generator.inputs(*args).items()} == files, k)
            row = frozen[group][k]
            need(len(q) == 20 * len(row) + 3, k)
            check_row(group, args, row, q)
            old = tuple(q[n] for n in sorted(q))
            new = tuple(tuple(v[p] for p in PHASES) for v in row)
            panel[args] = old, new
            whole[old][new] += 1
            for i, masks in enumerate(new):
                legacy = tuple(q[n] for n in sorted(q) if n.startswith(f"no_delivery_object_{i}_"))
                need(len(legacy) == 20, (k, i))
                positions[legacy][masks] += 1
        need(len(panel) == len(frozen[group]) == len(prior), group)
        report[group] = {
            "settings": len(panel), "generations": sum(len(v[1]) for v in panel.values()),
            "generation": stats(positions), "workflow": stats(whole),
            "example": examples(group, panel, generator),
        }
        if group == "v442":
            report[group]["atomic_vs_split"] = compare_split(panel)
        else:
            initial_example(panel)
    return report


if __name__ == "__main__":
    print(json.dumps(audit(), sort_keys=True, indent=2))
