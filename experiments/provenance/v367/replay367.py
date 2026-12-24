"""Read back the generated subset and enumerate barrier-respecting completion orders."""

import json
import re
from collections import Counter, defaultdict
from itertools import permutations
from pathlib import Path

from reference367 import base, digest, encode, expected, inputs, need, registry

PIN = "18b0732bb93e8a167054d6983cafb6b8a56125441d90096bc93eaf2f207de037"


def decode(key, files):
    old = base.inputs(key.rsplit("-", 1)[0])
    need(
        files["settings.json"] == old["settings.json"]
        and files["reader.yml"] == old["reader.yml"],
        "receiver",
    )
    y = files["source.yml"].decode()
    head, body = old["source.yml"].decode().split("      - parallel:\n")
    need(y.startswith(head) and y.endswith("      - wait-all:\n"), "layout")
    group = y[len(head) :].removesuffix("      - wait-all:\n")
    normalized = "".join(
        "    " + s
        for s in group.splitlines(keepends=True)
        if s != "        background: true\n"
    )
    need(normalized == body, "children differ")
    child = re.compile(
        r"      - uses: actions/upload-artifact@v4\n(        background: true\n)?"
        r"        continue-on-error: (true|false)\n        with:\n"
        r"          name: (report|helper)\n          path: note(\d)\.txt\n"
    )
    items = list(child.finditer(group))
    need(
        "".join(m[0] for m in items) == group
        and all(int(m[4]) == i for i, m in enumerate(items)),
        "child structure",
    )
    layout = "".join("R" if m[3] == "report" else "H" for m in items)
    soft = "".join("1" if m[2] == "true" else "0" for m in items)
    mask = "".join("B" if m[1] else "F" for m in items)
    permissions = re.findall(
        r"permissions: \{actions: read, contents: (read|write)\}",
        files["reader.yml"].decode(),
    )
    write = "".join("1" if p == "write" else "0" for p in permissions)
    need(key == f"{layout}-{soft}-{write}-{mask}", key)
    return layout, soft, write, mask


def replay(layout, soft, write, mask):
    n = len(mask)
    routes, orders, skipped = set(), set(), set()
    occupied, entries = defaultdict(set), defaultdict(set)
    for sequence in permutations(range(n)):
        if any(
            mask[i] == "F" and any(j > i for j in sequence[:k])
            for k, i in enumerate(sequence)
        ):
            continue
        owners = {}
        state = ["open"] * n
        first = None
        snapshots = []
        for i in sequence:
            if state[i] == "skip":
                continue
            label = layout[i]
            if label not in owners:
                owners[label] = i
                state[i] = "saved"
                if label == "R":
                    first = tuple(state)
            elif soft[i] == "1":
                state[i] = "tolerated"
            else:
                state[i] = "hard"
                if mask[i] == "F":
                    for j in range(i + 1, n):
                        need(state[j] == "open", "later completion before barrier")
                        state[j] = "skip"
                        skipped.add(j)
            if first:
                snapshots.append(tuple(state))
        orders.add(tuple(i for i in sequence if state[i] != "skip"))
        outcome = int("hard" in state)
        routes.add((owners["R"], outcome))
        entries[first].add(write[outcome])
        for s in snapshots:
            occupied[s].add(write[outcome])
    rights = {write[f] for _, f in routes}
    answered = {
        "no_pr_object_available": bool(routes),
        "no_pr_object_restored": bool(routes),
        "no_pr_artifact_boundary": "1" in rights,
        "sender_failed": any(f == 1 for _, f in routes),
        "to_success": any(f == 0 for _, f in routes),
        "to_failure": any(f == 1 for _, f in routes),
        "joint": False,
        "terminal_without_receipt": False,
    }
    terminal = [{v} for v in rights]
    for name, states, begins in (
        ("saved", occupied.values(), entries.values()),
        ("sent", terminal, terminal),
    ):
        prefix = "no_boundary_outcome_" + name
        answered[prefix] = bool(states)
        answered[prefix + "_yes"] = "1" in rights
        answered[prefix + "_no"] = "0" in rights
        answered[prefix + "_may_diverge"] = bool(states)
        answered[prefix + "_may_block"] = not all(states)
        for mid, sets in [("", states), ("_entry", begins)]:
            for suffix, goal in [
                ("_only_no", {"0"}),
                ("_only_yes", {"1"}),
                ("_branch", {"0", "1"}),
                ("_stuck", set()),
            ]:
                answered[prefix + mid + suffix] = goal in sets
    for i, label in enumerate(layout):
        answered[f"child{i}_skipped"] = i in skipped
        if label == "R":
            answered[f"child{i}_success"] = (i, 0) in routes
            answered[f"child{i}_failure"] = (i, 1) in routes
    return answered, len(orders)


def audit():
    rows = registry()
    need(digest(encode(rows)) == PIN, "registration")
    by_width = defaultdict(Counter)
    changes = Counter()
    serial = {}
    for key, rec in rows.items():
        layout, soft, write, mask = decode(key, inputs(key))
        got, n = replay(layout, soft, write, mask)
        need(got == rec["expected"], key)
        line = by_width[len(mask)]
        line["settings"] += 1
        line["questions"] += len(got)
        line["orders"] += n
        line["skipped"] += any(v for k, v in got.items() if k.endswith("_skipped"))
        line["both_sender_outcomes"] += got["to_success"] and got["to_failure"]
        line["both_privilege_outcomes"] += (
            got["no_boundary_outcome_saved_yes"] and got["no_boundary_outcome_saved_no"]
        )
        for k in (
            "sender_failed",
            "to_success",
            "no_pr_artifact_boundary",
            "no_boundary_outcome_saved_entry_branch",
            "no_boundary_outcome_sent_entry_branch",
        ):
            line[k] += got[k]
        baseline = key.rsplit("-", 1)[0] + "-" + "F" * len(mask)
        if baseline not in serial:
            ref = expected(baseline)
            need((ref, 1) == replay(layout, soft, write, "F" * len(mask)), "serial")
            serial[baseline] = ref
        diff = [k for k, b in got.items() if b != serial[baseline][k]]
        line["serial_different"] += bool(diff)
        for k in diff:
            changes[("mixed_only:" if got[k] else "serial_only:") + k] += 1
    need(len(rows) == 2656 and len(serial) == 480, "cardinality")
    total = Counter()
    for line in by_width.values():
        total.update(line)
    need(
        total["questions"] == 112672
        and total["no_boundary_outcome_sent_entry_branch"] == 0,
        "totals",
    )
    return {
        "pin": PIN,
        "mixed_by_width": by_width,
        "mixed_total": total,
        "serial_supplement": {
            "unique": len(serial),
            "changes": changes,
            "cells": sum(changes.values()),
        },
    }


if __name__ == "__main__":
    result = audit()
    data = (json.dumps(result, sort_keys=True, indent=2) + "\n").encode()
    need(data == Path(__file__).with_name("summary.json").read_bytes(), "summary")
    print(result["pin"], result["mixed_total"])
