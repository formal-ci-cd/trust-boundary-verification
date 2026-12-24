"""Retrospective check: work backward over a serial saved-generation graph.

No imports from the conversion, oracle, simulation or scoring implementations.
The two branch values are part of the state, never a fresh choice per step.
"""

import json
from collections import Counter
from functools import cache
from itertools import product
from pathlib import Path

V = Path(__file__).resolve().parents[1]


def need(ok, message):
    if not ok:
        raise ValueError(message)


def answers(seq, gate, selected):
    # These finite controls explicitly allow indefinite waiting at every C and D.
    @cache
    def children(state):
        topic, pos, owner, failed = state
        if pos == len(seq):
            return ()
        ch = seq[pos]
        j = pos + 1
        if ch == "S" or (ch == "T" and not topic) or (failed and ch != "A"):
            return ((topic, j, owner, failed),)
        conflict = (topic, j, owner, failed or ch not in "KT")
        if ch == "C":
            return (conflict,)
        return (conflict, (topic, j, j, failed))

    @cache
    def outcomes(state):
        if not children(state):
            _, _, owner, failed = state
            accepted = gate == "all" or gate == ("failure" if failed else "success")
            return 1 if accepted and selected in (None, owner) else 2
        result = 0
        for s in children(state):
            result |= outcomes(s)
        return result

    states = {(topic, 0, 0, False) for topic in [False, True]}
    while True:
        new = states | {t for s in states for t in children(s)}
        if new == states:
            break
        states = new
    # C is the selected owner (or any live owner); D adds final sender status.
    result = []
    for sent in (False, True):
        in_phase = {
            s
            for s in states
            if selected in (None, s[2]) and (not sent or not children(s))
        }
        entry = {t for s in states - in_phase for t in children(s) if t in in_phase}
        entry.update(s for s in in_phase if s[1] == 0)
        now = {outcomes(s) for s in in_phase}
        start = {outcomes(s) for s in entry}
        result.extend(
            (
                bool(now),
                any(i & 1 for i in now),
                any(i & 2 for i in now),
                3 in now,
                0 in now,
                1 in now,
                2 in now,
                1 in start,
                2 in start,
                3 in start,
                0 in start,
                False,
                bool(now),
            )
        )
    return "".join(str(int(x)) for x in result)


def audit():
    header, *raw = map(json.loads, (V / "v312/answers.jsonl").read_bytes().splitlines())
    table = dict(raw)
    need(
        len(table) == len(raw) == 5832 and not header["summary"]["unknown"], "inventory"
    )
    patterns = Counter()
    aggregates = {}
    overlaps = {}
    for n in (2, 3):
        for rule, gate in product(
            product("SCRKTA", repeat=n), ("success", "failure", "all")
        ):
            seq = "".join(rule)
            aggregate = answers(seq, gate, None)
            for index in range(n + 1):
                selected = answers(seq, gate, index)
                for write in (0, 1):
                    key = f"{seq}-{gate}-{write}"
                    name = key + "-" + str(index)
                    need(table[name] == selected + aggregate, name)
                    aggregates[key] = aggregate
                    if selected[9] == "1":
                        kinds = selected[7:9]
                        patterns[kinds] += 1
                        overlaps.setdefault(kinds, name)

    def counts(rows):
        return [c.count("1") for c in zip(*rows, strict=True)]

    left = [v[:26] for v in table.values()]
    for tag, rows in (("selected", left), ("all", list(aggregates.values()))):
        need(counts(rows) == header["summary"][tag]["counts"], tag)
    return {
        "cross_checked": len(table) * 52,
        "after_aggregate_dedup": 26 * (len(left) + len(aggregates)),
        "write_twin_pairs": len(table) // 2,
        "entry_yes_no_among_branch": dict(sorted(patterns.items())),
        "examples": overlaps,
        "only_after_entry": sum(x[5] + x[7] == "10" for x in left),
        "all_y": sum(x[0] + x[2] + x[4] == "100" for x in left),
    }


if __name__ == "__main__":
    print(audit())
