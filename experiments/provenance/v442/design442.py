"""Two senders and two receivers. All inputs are inert synthetic fixtures."""

import hashlib
import json
import sys
from functools import lru_cache
from itertools import product
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path.insert(0, str(D.parent / "v431"))
from design431 import inputs as serial_inputs

ORDERS = ("free", "ab", "ba")
MODES = ("NN", "NR", "RN", "RR")
READERS = ("SFrw", "SAwr", "AFrw", "AAwr")
ALTERNATIVES = ("empty", "rollback")


def encode(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def settings():
    return product(ORDERS, MODES, "01", "01", "01", READERS, "0u")


def key(order, modes, split, delete, fixed, reader, token):
    return f"{order}-{modes}-{split}{delete}{fixed}-{reader}-{token}"


PILOT = {
    key(order, modes, split, str(int(j >= 2)), str(j % 2), READERS[(i + j + 1) % 4],
        "0u"[(i + j + 1) % 2])
    for i, order in enumerate(ORDERS)
    for j, modes in enumerate(MODES)
    for split in "01"
}


def inputs(order, modes, split, delete, fixed, reader, token):
    y = serial_inputs("N", "0", delete, fixed, reader[:2], reader[2:], token)
    source = "name: Notes\non: pull_request\njobs:\n"
    for i, job in enumerate("ab"):
        source += f"  {job}:\n"
        if order != "free" and order[1] == job:
            source += f"    needs: {order[0]}\n"
        source += f"""    runs-on: ubuntu-latest
    permissions: {{contents: {"read" if i == 0 else "write"}}}
    steps:
      - run: echo sample{job} > {job}.txt
      - uses: actions/upload-artifact@v4
        with:
          name: report
          path: {job}.txt
          overwrite: {str(modes[i] == "R").lower()}
"""
    cfg = json.loads(y["settings.json"])
    cfg["split_artifact_overwrite"] = split == "1"
    return {**y, "source.yml": source.encode(), "settings.json": encode(cfg)}


@lru_cache(maxsize=None)
def graph(order, modes, split, delete, fixed, variant):
    # E: before echo. U: ready for upload. C: deletion passed. S/F/Z: done.
    start = ("EE", None)
    pending = [start]
    reached = {}
    entries = [set(), set()]
    terminal = [set(), set()]

    def moves(pc, live, i):
        step = pc[i]
        if step == "E":
            if order != "free" and order[1] == "ab"[i]:
                if pc[1 - i] == "F":
                    yield "Z", live
                if pc[1 - i] != "S":
                    return
            yield "U", live
            if fixed == "0":
                yield "F", live
            return
        if step not in "UC":
            return
        replacing = step == "U" and modes[i] == "R"
        stores = {live}
        if replacing:
            stores = {None} if delete == "1" else {None, live}
        for slot in stores:
            if replacing and split == "1" and not (variant == "empty" and live is None):
                yield "C", slot
            elif slot is not None:
                yield "F", slot
            else:
                yield "S", i
                if fixed == "0":
                    restore = variant == "rollback" and replacing and split == "0"
                    yield "F", live if restore else None

    while pending:
        state = pending.pop()
        if state in reached:
            continue
        pc, live = state
        after = set()
        for i in (0, 1):
            for next_step, slot in moves(pc, live, i):
                child = pc[:i] + next_step + pc[i + 1:], slot
                after.add(child)
                if next_step == "S":
                    entries[i].add(child)
        reached[state] = after
        if not after:
            if not set(pc) <= set("SFZ"):
                raise ValueError(("unfinished", state))
            if live is not None:
                terminal[live].add(state)
        pending.extend(after)

    @lru_cache(maxsize=None)
    def ends(state):
        if not reached[state]:
            pc, live = state
            return {(live, "F" if "F" in pc else "S")}
        return set().union(*(ends(child) for child in reached[state]))

    result = {
        (i, phase): [ends(state) for state in group[i]]
        for phase, group in (("saved", entries), ("sent", terminal))
        for i in (0, 1)
    }
    ends.cache_clear()
    return result


def predict(order, modes, split, delete, fixed, reader, token, *, variant="main"):
    if variant not in ("main", *ALTERNATIVES):
        raise ValueError(variant)
    by_phase = graph(order, modes, split, delete, fixed, variant)
    receipts = {}
    for status in "SF":
        jobs = []
        for guard, right in zip(reader[:2], reader[2:], strict=True):
            if guard not in ("A", status):
                jobs.append("-")
            else:
                jobs.append(right if fixed == "1" else right + "-")
        receipts[status] = {frozenset(pair) - {"-"} for pair in product(*jobs)}
    answers = {}
    restored = write = gain = False
    for (i, phase), groups in by_phase.items():
        base = f"no_delivery_object_{i}_{phase}"
        options = []
        common = False
        for allowed in ("01" if token == "u" else "0"):
            source_writes = i == 1 and allowed == "1"
            initial = set()
            for continuations in groups:
                choices = set()
                for live, status in continuations:
                    if live != i:
                        choices.add("M")
                        continue
                    for received in receipts[status]:
                        restored |= bool(received)
                        write |= "w" in received
                        elevated = "w" in received and not source_writes
                        gain |= elevated
                        choices.add("G" if elevated else "P" if received else "M")
                initial.update(choices)
                options.append(choices)
            common |= {"G", "P"} <= initial
        answers[base] = bool(groups)
        answers[base + "_same_initial"] = common
        answers[base + "_entry_stuck"] = any(not c for c in options)
        for name, labels in (
            ("gain", "G"), ("plain", "P"), ("missing", "M"),
            ("gain_missing", "GM"), ("plain_missing", "PM"),
            ("both_received", "GP"), ("three", "GPM"),
        ):
            answers[base + "_entry_" + name] = any(set(labels) <= c for c in options)
    answers["no_pr_object_restored"] = restored
    answers["no_pr_object_restored_contents_write"] = write
    answers["no_pr_artifact_boundary"] = gain
    return answers


def cases():
    for args in settings():
        yield key(*args), inputs(*args), predict(*args)


def snapshot():
    return {k: [{n: sha(v) for n, v in y.items()}, sha(encode(q)), k in PILOT]
            for k, y, q in cases()}


def alternatives():
    changes = {name: {} for name in ALTERNATIVES}
    for args in settings():
        main = predict(*args)
        for name in ALTERNATIVES:
            other = predict(*args, variant=name)
            diff = {n: v for n, v in other.items() if v != main[n]}
            if diff:
                changes[name][key(*args)] = diff
    return changes


if __name__ == "__main__":
    print(encode(snapshot()).decode(), end="")
