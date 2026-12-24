"""Enumerate continuations for each prefix of a fixed serial upload history."""

import sys
from collections import defaultdict
from itertools import product
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v191"))
from series import frozen, material, sha

# Each phase uses the same order. Entries are state predicates on entering a phase.
KEYS = (
    "",
    "_yes",
    "_no",
    "_branch",
    "_stuck",
    "_only_yes",
    "_only_no",
    "_entry_only_yes",
    "_entry_only_no",
    "_entry_branch",
    "_entry_stuck",
    "_may_block",
    "_may_diverge",
)


def history(seq, topic, decisions):
    owner, failed = 0, False
    yield owner, failed
    for i, (ch, replace) in enumerate(zip(seq, decisions, strict=True), 1):
        if ch != "S" and (not failed or ch == "A") and (topic or ch != "T"):
            if ch != "C" and replace:
                owner = i
            elif ch not in ("K", "T"):
                failed = True
        yield owner, failed


def features(prefixes, entries):
    kinds = list(prefixes.values())
    steps = [prefixes[p] for p in entries]
    return (
        bool(kinds),
        any(True in v for v in kinds),
        any(False in v for v in kinds),
        {True, False} in kinds,
        False,
        {True} in kinds,
        {False} in kinds,
        {True} in steps,
        {False} in steps,
        {True, False} in steps,
        False,
        False,
        bool(kinds),
    )


def expected(seq, gate):
    # The source job is serial, so its step, current owner and failure bit determine
    # all remaining choices once the branch is fixed. No hidden future input is fixed.
    paths = defaultdict(lambda: defaultdict(set))
    first = defaultdict(set)
    for topic in [False, True]:
        for decisions in product((False, True), repeat=len(seq)):
            path = list(history(seq, topic, decisions))
            last, failed = path[-1]
            received = gate == "all" or (gate == "failure") == failed
            for i, (owner, fail) in enumerate(path):
                state = (topic, i, owner, fail)
                for key in (-1, owner):
                    got = received and key in (-1, last)
                    paths[key, "saved"][state].add(got)
                    if i == 0 or (key != -1 and owner != path[i - 1][0]):
                        first[key, "saved"].add(state)
                    if i == len(seq):
                        paths[key, "sent"][state].add(got)
                        first[key, "sent"].add(state)
    return [
        "".join(
            str(int(x))
            for phase in ("saved", "sent")
            for x in features(paths[k, phase], first[k, phase])
        )
        for k in range(-1, len(seq) + 1)
    ]


def registry():
    records = {}
    for length in (2, 3):
        for seq in map("".join, product("SCRKTA", repeat=length)):
            for gate in ("all", "success", "failure"):
                predictions = expected(seq, gate)
                for write in [False, True]:
                    files = material(seq, gate, write)
                    records[f"{seq}-{gate}-{int(write)}"] = {
                        "hashes": {k: sha(v) for k, v in files.items()},
                        "answers": predictions,
                    }
    return records


if __name__ == "__main__":
    ref = registry()
    print(sha(frozen(ref)))
    for kind in ("selected", "all"):
        values = [
            row
            for v in ref.values()
            for row in (v["answers"][1:] if kind == "selected" else v["answers"][:1])
        ]
        print(kind, len(values), [c.count("1") for c in zip(*values, strict=True)])
