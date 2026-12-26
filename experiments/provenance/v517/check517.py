"""Enumerate concrete sender states. The only experiment input is the v516 plan."""

import json
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import combinations_with_replacement


def cases():
    for k in (2, 3):
        for deps in combinations_with_replacement(range(1 << k), k):
            for force in (False, True):
                yield k, deps, force


def detail(k, deps, force_delete):
    if (k not in (2, 3, 4) or len(deps) != k or type(force_delete) is not bool
            or any(type(d) is not int or d < 0 or d >= 1 << k for d in deps)):
        raise ValueError("expected two through four b jobs, k c dependency masks, and a bool")

    # Job indices: a=0, b1..bk=1..k, c1..ck=k+1..2k. -1 means vacant.
    parents = [()] * (k + 1)
    for dep in deps:
        parents.append((0,) + tuple(j + 1 for j in range(k) if dep & (1 << j)))

    def next_states(pc, owner):
        for i, phase in enumerate(pc):
            if phase == "w":
                prior = [pc[p] for p in parents[i]]
                if any(result not in "SFZ" for result in prior):
                    continue
                if any(result != "S" for result in prior):
                    yield pc[:i] + "Z" + pc[i + 1:], owner
                    continue
                # Successful preparation. a can create, other jobs next delete.
                yield pc[:i] + ("p" if i == 0 else "d") + pc[i + 1:], owner
            elif phase == "d":
                pending = pc[:i] + "p" + pc[i + 1:]
                yield pending, -1
                if not force_delete and owner != -1:
                    yield pending, owner
            elif phase == "p":
                if owner == -1:
                    yield pc[:i] + "S" + pc[i + 1:], i
                else:
                    yield pc[:i] + "F" + pc[i + 1:], owner

    @lru_cache(maxsize=None)
    def completions(pc, owner):
        if set(pc) <= set("SFZ"):
            if owner != 0:
                return 4
            # Keep the unexpected successful-sender branch visible in the result.
            return 1 if "F" in pc else 2
        mask = 0
        for child in next_states(pc, owner):
            mask |= completions(*child)
        if not mask:
            raise ValueError(("nonterminal dead end", pc, owner))
        return mask

    # Stop the prefix search on the transition creating a. Do not collect later
    # states merely because a remains present, or merge entries by success count.
    todo = [("w" * len(parents), -1)]
    seen, rows = set(), set()
    while todo:
        pc, owner = todo.pop()
        if (pc, owner) in seen:
            continue
        seen.add((pc, owner))
        for after, slot in next_states(pc, owner):
            if after[0] == "S":
                b = after[1:k + 1]
                successful = sum(1 << i for i, phase in enumerate(b) if phase == "S")
                rows.add((successful, b.count("p"), b.count("w") + b.count("d"),
                          completions(after, slot)))
            elif after[0] != "F":
                todo.append((after, slot))
    completions.cache_clear()
    return rows


def reachable(k, deps, force_delete):
    return {(s, p, m) for s, p, _, m in detail(k, deps, force_delete)}


def verify():
    counts = Counter()
    for k, deps, force in cases():
        rows = detail(k, deps, force)
        triples = {(s, p, m) for s, p, _, m in rows}
        masks = {m for _, _, m in triples}
        if not masks or not masks <= {1, 4, 5}:
            raise ValueError(("unexpected ending", k, deps, force, masks))
        if force and 5 in masks or not force and 4 in masks:
            raise ValueError(("delete control", k, deps, force, masks))
        by_sp = defaultdict(set)
        for s, p, m in triples:
            by_sp[s, p].add(m)
        counts[k, force, "cases"] += 1
        counts[k, force, "triples"] += len(triples)
        counts[k, force, "distinct_unconditioned"] += len(masks)
        counts[k, force, "ambiguous_sp"] += sum(len(v) > 1 for v in by_sp.values())
        counts[k, force, "cases_with_G_only"] += 1 in masks
        if k == 3 and deps == (2, 2, 2):
            if {(u, m) for s, p, u, m in rows if (s, p) == (1, 1)} != {
                    (0, 1), (1, 4 if force else 5)}:
                raise ValueError("entry identity lost")
    if sum(v for (_, _, field), v in counts.items() if field == "cases") != 260:
        raise ValueError("scope")
    return {"k%d-%s" % (k, "forced" if force else "free"): {
            field: n for (j, forced, field), n in counts.items() if (j, forced) == (k, force)
        } for k in (2, 3) for force in (False, True)}


if __name__ == "__main__":
    print(json.dumps(verify(), sort_keys=True, indent=2))
