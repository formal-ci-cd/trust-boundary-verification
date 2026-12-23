"""Independent event enumeration with dependencies, failures, and one shared name."""

import sys
from collections import Counter
from functools import cache
from itertools import permutations, product
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v247"))
from design247 import answers, encode, multi, policy, require, sha, three

JOBS = "abc"
EDGES = tuple(permutations(range(3), 2))


def graphs():
    for mask in range(64):
        edges = [(i, j) for n, (i, j) in enumerate(EDGES) if mask & (1 << n)]
        orders = sum(
            all(order.index(i) < order.index(j) for i, j in edges)
            for order in permutations(range(3))
        )
        if orders:
            yield (
                mask,
                tuple(tuple(i for i, j in edges if j == k) for k in range(3)),
                orders,
            )


def describe(modes, deps, split):
    # A job can be skipped if its needs did not succeed. A tolerated collision
    # concludes successfully. A split delete can remove the current owner.
    reachable = {}

    @cache
    def complete(state, owner):
        terminals = set()
        if all(x in "FSX" for x in state):
            require(owner is not None, "empty")
            terminals.add((owner, "review" if "F" in state else "report"))

        def advance(i, phase, value):
            nxt = state[:i] + phase + state[i + 1 :]
            terminals.update(complete(nxt, value))

        for i, status in enumerate(state):
            if status not in "WD":
                continue
            prev = [state[p] for p in deps[i]]
            if any(t in "WD" for t in prev):
                continue
            if any(t != "S" for t in prev):
                advance(i, "X", owner)
                continue
            kind = modes[i]
            deletion = status == "W" and kind >= 3
            for old in (owner, None) if deletion and owner is not None else (owner,):
                if deletion and split:
                    advance(i, "D", old)
                elif old is None:
                    advance(i, "S", i)
                else:
                    advance(i, "F" if kind in (1, 3) else "S", old)
        require(terminals, "no termination")
        reachable[state, owner] = terminals
        return terminals

    complete("WWW", None)
    results = []
    for i, reader in product(range(3), ("report", "review")):
        live = []
        final = []
        for (state, owner), ends in reachable.items():
            if owner != i:
                continue
            flags = {x == (i, reader) for x in ends}
            live.append(flags)
            if not set(state).intersection("WD"):
                final.append(flags)
        results.append(
            (policy(JOBS[i], reader, "card"), answers(live, final, reader == "review"))
        )
    complete.cache_clear()
    return results


def cases():
    for mask, deps, orders in graphs():
        for modes in product(range(1, 5), repeat=3):
            key = f"{mask:02d}-" + "".join(map(str, modes))
            y = multi.material(modes)
            for i, parents in enumerate(deps):
                if parents:
                    marker = f"  {JOBS[i]}:\n".encode()
                    line = (
                        "    needs: [" + ", ".join(JOBS[p] for p in parents) + "]\n"
                    ).encode()
                    require(y["source.yml"].count(marker) == 1, key)
                    y["source.yml"] = y["source.yml"].replace(marker, marker + line)
            first = describe(modes, deps, False)
            if mask == 0:
                require(first == three(modes), key)
            second = describe(modes, deps, True)
            if orders == 1 or max(modes) < 3:
                require(first == second, key)
            yield key, orders, y, first, second


def design():
    result = {}
    for k, orders, y, a, b in cases():
        result[k] = {
            "orders": orders,
            "sha": {n: sha(f) for n, f in y.items()},
            "answers": [[x[1] for x in seq] for seq in (a, b)],
        }
    require(len(result) == 1600, "panel")
    return result


def summary(table):
    n = Counter()
    for r in table.values():
        x, y = r["answers"]
        category = (
            "total" if r["orders"] == 1 else "partial" if r["orders"] < 6 else "free"
        )
        n[category + "_settings"] += 1
        n[category + "_changed"] += x != y
        n["changed_restore"] += any(a[1] != b[1] for a, b in zip(x, y, strict=True))
        n["changed_fork"] += any(a[6] != b[6] for a, b in zip(x, y, strict=True))
        for a, b in zip(x, y, strict=True):
            for label, i in [("save", 0), ("restore", 1), ("write", 2), ("fork", 6)]:
                n["one_" + label] += a[i]
                n["two_" + label] += b[i]
                n["lost_" + label] += a[i] and not b[i]
            n["fork_only"] += a[1] == b[1] and a[6] != b[6]
    return dict(n)


if __name__ == "__main__":
    d = design()
    print(sha(encode(d)))
    print(summary(d))
