"""Independent launch graph for inert uploads with foreground barriers."""

import sys
from collections import Counter
from functools import cache
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v347"))
import reference347 as base
from reference347 import digest, encode, need


def parse(key, *, serial=False):
    original, mask = key.rsplit("-", 1)
    layout, soft, write = base.parse(original)
    mixed = mask.startswith("B") and "F" in mask and set(mask) <= {"B", "F"}
    need(len(mask) == len(layout) and (mixed or (serial and set(mask) == {"F"})), key)
    return layout, soft, write, mask


def inputs(key):
    _, _, _, mask = parse(key)
    files = base.inputs(key.rsplit("-", 1)[0])
    header, children = files["source.yml"].decode().split("      - parallel:\n")
    lines = []
    modes = iter(mask)
    for line in children.splitlines(keepends=True):
        need(line.startswith("          "), "child indent")
        lines.append(line[4:])
        if line.startswith("          - uses: ") and next(modes) == "B":
            lines.append("        background: true\n")
    need(next(modes, None) is None, "number of children")
    files["source.yml"] = (header + "".join(lines) + "      - wait-all:\n").encode()
    return files


@cache
def graph(layout, soft, mask):
    """Memoize futures by each child's exact status and the launch/wait/join phase."""
    n = len(layout)
    children = range(n)
    saved, entries, skipped = set(), set(), set()
    steps = Counter()

    @cache
    def visit(status, phase):
        steps[phase] += 1
        winners = {layout[i]: i for i in children if status[i] == "saved"}
        if phase == "joined":
            need(
                "R" in winners and "running" not in status and "pending" not in status,
                "join",
            )
            return frozenset({(winners["R"], "failed" in status)})

        def change(i, result):
            return status[:i] + (result,) + status[i + 1 :]

        active_f = any(mask[i] == "F" and status[i] == "running" for i in children)
        failed_f = any(mask[i] == "F" and status[i] == "failed" for i in children)
        ends = set()
        if phase == "launch" and not active_f:
            if "pending" in status:
                i = status.index("pending")
                if failed_f:
                    skipped.add(i)
                    ends.update(visit(change(i, "skipped"), phase))
                else:
                    ends.update(visit(change(i, "running"), phase))
            else:
                ends.update(visit(status, "wait"))
        if phase == "wait" and "running" not in status:
            ends.update(visit(status, "joined"))

        # Completing a background child remains possible while a foreground child runs.
        for i in children:
            if status[i] != "running":
                continue
            result = (
                "saved"
                if layout[i] not in winners
                else ("tolerated" if soft[i] else "failed")
            )
            tail = visit(change(i, result), phase)
            if result == "saved" and layout[i] == "R":
                entries.add(tail)
            ends.update(tail)
        need(ends, "nonterminal with no finite completion")
        if "R" in winners:
            saved.add(frozenset(ends))
        return frozenset(ends)

    ends = visit(("pending",) * n, "launch")
    sent = {frozenset({end}) for end in ends}
    need(
        entries and entries <= saved and sent <= saved and not skipped & {0, 1},
        "observations",
    )
    return (
        ends,
        frozenset(saved),
        frozenset(entries),
        frozenset(sent),
        frozenset(skipped),
        dict(steps),
    )


def expected(key):
    """True means reachable. All-F masks are an optional, unregistered serial control."""
    layout, soft, write, mask = parse(key, serial=True)
    ends, saved, entries, sent, skipped, _ = graph(layout, soft, mask)
    answers = {
        "no_pr_object_available": True,
        "no_pr_object_restored": True,
        "no_pr_artifact_boundary": any(write[failed] for _, failed in ends),
        "sender_failed": any(failed for _, failed in ends),
        "to_success": any(not failed for _, failed in ends),
        "to_failure": any(failed for _, failed in ends),
        "joint": False,
        "terminal_without_receipt": False,
    }
    # Only the outcome vocabulary and the reader/permission mapping are reused.
    answers.update(base.formulas("saved", saved, entries, write))
    answers.update(base.formulas("sent", sent, sent, write))
    for i, s in enumerate(layout):
        answers[f"child{i}_skipped"] = i in skipped
        if s == "R":
            for failed, reader in enumerate(base.READERS):
                answers[f"child{i}_{reader}"] = (i, bool(failed)) in ends
    need(len(answers) == 34 + len(layout) + 2 * layout.count("R"), key)
    return answers


def registry():
    rows = {}
    for layout in base.LAYOUTS:
        for suffix in product("BF", repeat=len(layout) - 1):
            if "F" not in suffix:
                continue
            for soft in product("01", repeat=len(layout)):
                for write in ("00", "01", "10", "11"):
                    key = f"{layout}-{''.join(soft)}-{write}-B{''.join(suffix)}"
                    rows[key] = {
                        "inputs": {
                            name: digest(blob) for name, blob in inputs(key).items()
                        },
                        "expected": expected(key),
                    }
    return rows


if __name__ == "__main__":
    r = registry()
    count = sum(len(row["expected"]) for row in r.values())
    need(
        len(r) == len({tuple(row["inputs"].values()) for row in r.values()}) == 2656
        and count == 112672,
        "panel",
    )
    print(digest(encode(r)), len(r), count)
    print(
        Counter(k for row in r.values() for k, flag in row["expected"].items() if flag)
    )
