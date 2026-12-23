"""Explicit count-state model, independent of YAML, SMV and the threshold formula."""

import sys
from collections import deque
from pathlib import Path


def explore(n, k, split):
    # Only the singled-out ordinary writer can create TARGET. All other
    # generations can be merged, since both their name and their reader agree.
    EMPTY, TARGET, OTHER = range(3)
    root = (True, n - 1, k, 0, EMPTY, False)
    todo = deque([root])
    seen = {root}
    successors = {}
    future = {}
    ends = set()
    while todo:
        state = todo.popleft()
        special, normal, fresh, pending, owner, failed = state
        nxt = set()
        if special:
            nxt.add(
                (
                    False,
                    normal,
                    fresh,
                    pending,
                    owner or TARGET,
                    failed or owner != EMPTY,
                )
            )
        if normal:
            nxt.add(
                (
                    special,
                    normal - 1,
                    fresh,
                    pending,
                    owner or OTHER,
                    failed or owner != EMPTY,
                )
            )
        if fresh:
            for slot in {owner, EMPTY}:
                if split:
                    nxt.add((special, normal, fresh - 1, pending + 1, slot, failed))
                else:
                    nxt.add(
                        (special, normal, fresh - 1, pending, slot or OTHER, failed)
                    )
        if pending:
            nxt.add((special, normal, fresh, pending - 1, owner or OTHER, failed))
        if not nxt:
            if owner == EMPTY:
                raise ValueError("empty at completion")
            future[state] = {owner == TARGET and not failed}
            ends.add(state)
        successors[state] = nxt
        todo.extend(nxt - seen)
        seen.update(nxt)

    # Number of remaining transitions strictly decreases in every step.
    def remaining(s):
        return s[0] + s[1] + (2 if split else 1) * s[2] + s[3]

    for state in sorted(seen, key=remaining):
        if state in ends:
            continue
        future[state] = set().union(*(future[t] for t in successors[state]))

    def properties(states, tag):
        possible = [future[t] for t in states if t[4] == TARGET]
        return {
            tag: bool(possible),
            tag + "_yes": any(True in v for v in possible),
            tag + "_no": any(False in v for v in possible),
            tag + "_branch": any(len(v) == 2 for v in possible),
            tag + "_stuck": any(not v for v in possible),
        }

    hit = True in future[root]
    return (
        {
            "saved": any(s[4] == TARGET for s in seen),
            "restore": hit,
            "write": hit,
            **properties(seen, "c"),
            **properties(ends, "d"),
        },
        len(seen),
    )


def compute():
    from threshold import encode, prediction, sha

    table = {}
    for total in range(1, 31):
        for n in range(1, total + 1):
            for split in (False, True):
                k = total - n
                key = f"{n:02}-{k:02}-" + ("split" if split else "atomic")
                obs, size = explore(n, k, split)
                if obs != prediction(n, k, split):
                    raise ValueError((key, obs))
                table[key] = {"results": obs, "states": size}
    return {
        "cases": len(table),
        "sha": sha(encode(table)),
        "max_states": max(r["states"] for r in table.values()),
        "fork": [
            k
            for k, r in table.items()
            if r["results"]["c_branch"]
            and k.endswith("split")
            and not table[k.replace("split", "atomic")]["results"]["c_branch"]
        ],
    }


if __name__ == "__main__":
    from threshold import encode

    report = compute()
    print(
        "models",
        report["cases"],
        "max_states",
        report["max_states"],
        "new forks",
        len(report["fork"]),
        report["fork"][:3],
        report["sha"],
    )
    if len(sys.argv) > 1:
        with Path(sys.argv[1]).open("xb") as f:
            f.write(encode(report))
