"""Derive outcomes for all two-name schedules, allowing the only report to be skipped."""

import json
import sys
from collections import Counter
from functools import cache
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v366"))
import test366 as mixed
from test366 import digest, encode, group, reference, require


def choices(alphabet, n):
    return map("".join, product(alphabet, repeat=n))


def inputs(k):
    layout, soft, write, order = k.split("-")
    files = group.inputs(f"{'R' * len(layout)}-{soft}-{write}")
    first, rest = files["source.yml"].decode().split("      - parallel:\n")
    lines = [first]
    for i, v in enumerate(layout):
        lines.append("      - uses: actions/upload-artifact@v4\n")
        if order[i] == "B":
            lines.append("        background: true\n")
        lines.append(
            "        continue-on-error: "
            + ("true" if soft[i] == "1" else "false")
            + "\n"
        )
        name = "report" if v == "R" else "helper"
        lines.append(
            f"        with:\n          name: {name}\n          path: note{i}.txt\n"
        )
    require(rest.count("uses:") == len(layout), "template")
    files["source.yml"] = ("".join(lines) + "      - wait-all:\n").encode()
    return files


@cache
def schedules(layout, soft, order):
    n = len(layout)
    entries = set()
    saved = set()
    skipped = set()

    def walk(i, active, winners, failed):
        # Only an incomplete foreground blocks launching the remaining suffix.
        start = i
        while i < n and order[i] == "B":
            i += 1
        open_b = active | frozenset(range(start, i))
        enabled = open_b | ({i} if i < n else set())
        if not enabled:
            return frozenset({(winners.get("R"), failed)})
        ends = set()
        for child in enabled:
            name = layout[child]
            fail = name in winners and soft[child] == "0"
            held = dict(winners)
            held.setdefault(name, child)
            next_index = i
            if child == i:
                next_index += 1
                if fail:
                    skipped.update(range(next_index, n))
                    next_index = n
            follow = walk(next_index, open_b - {child}, held, failed or fail)
            if "R" in held:
                saved.add(follow)
                if "R" not in winners:
                    entries.add(follow)
            ends.update(follow)
        return frozenset(ends)

    outcomes = walk(0, frozenset(), {}, False)
    require(outcomes and (None, False) not in outcomes, "missing cannot succeed")
    received = frozenset((i, f) for i, f in outcomes if i is not None)
    sent = {frozenset({e}) for e in received}
    require(sent <= saved and entries <= saved and not skipped & {0, 1}, "observations")
    return outcomes, received, saved, entries, sent, skipped


def answers(k):
    layout, soft, write, order = k.split("-")
    out, recv, saved, entry, sent, skipped = schedules(layout, soft, order)
    priv = [v == "1" for v in write]
    result = {
        "no_pr_object_available": bool(recv),
        "no_pr_object_restored": bool(recv),
        "no_pr_artifact_boundary": any(priv[f] for i, f in recv),
        "sender_failed": any(f for i, f in out),
        "to_success": any(not f for i, f in recv),
        "to_failure": any(f for i, f in recv),
        "joint": False,
        "terminal_without_receipt": (None, True) in out,
    }
    result.update(group.formulas("saved", saved, entry, priv))
    result.update(group.formulas("sent", sent, sent, priv))
    for i, s in enumerate(layout):
        result[f"child{i}_skipped"] = i in skipped
        if s == "R":
            for j, r in enumerate(group.READERS):
                result[f"child{i}_{r}"] = (i, bool(j)) in recv
    return result


def registry():
    old = reference.registry()
    require(digest(encode(old)) == mixed.PIN, "parent")
    new = {}
    for n in [2, 3, 4]:
        for layout in choices("HR", n):
            if "R" not in layout:
                continue
            for soft, rights, tail in product(
                choices("01", n), choices("01", 2), choices("BF", n - 1)
            ):
                if "F" not in tail:
                    continue
                k = f"{layout}-{soft}-{rights}-B{tail}"
                row = {
                    "expected": answers(k),
                    "inputs": {a: digest(b) for a, b in inputs(k).items()},
                }
                if layout in group.LAYOUTS:
                    require(old.pop(k) == row, k)
                else:
                    new[k] = row
    require(not old and len(new) == 4784, "frame")
    return new


def forecast():
    reg = registry()
    counts = Counter()
    pilot = {}
    for k, v in reg.items():
        e = v["expected"]
        layout = k.split("-")[0]
        mode = (
            "no_report"
            if not e["no_pr_object_available"]
            else "mixed"
            if e["terminal_without_receipt"]
            else "always"
        )
        pilot.setdefault((layout, mode), k)
        counts[mode] += 1
        counts["questions"] += len(e)
        counts["positive"] += e["no_pr_artifact_boundary"]
        counts["no_receipt"] += e["terminal_without_receipt"]
        counts["branch"] += e["no_boundary_outcome_saved_entry_branch"]
        counts["missing_failure_receiver"] += e["sender_failed"] and not e["to_failure"]
    return {
        "pin": digest(encode(reg)),
        "count": len(reg),
        "observations": dict(counts),
        "pilot": sorted(set(pilot.values()) | {"HHR-000-01-BFB", "HHR-000-10-BFB"}),
    }, reg


if __name__ == "__main__":
    print(json.dumps(forecast()[0], indent=2, sort_keys=True))
