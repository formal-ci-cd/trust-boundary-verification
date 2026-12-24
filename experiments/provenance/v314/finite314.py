"""Total finite CTL, without fairness. No workflow model or NuSMV dependencies."""

import json
from collections import Counter
from itertools import product
from pathlib import Path


def need(ok, label):
    if not ok:
        raise ValueError(label)


def relations(edges):
    """Index each CTL operator by its operand's set of states (integer bit mask)."""
    n = len(edges)
    full = (1 << n) - 1
    need(all(0 < e <= full for e in edges), "non-total")
    sets = range(full + 1)
    ex = [sum(1 << i for i, e in enumerate(edges) if e & s) for s in sets]
    ef = []
    eg = []
    for s in sets:
        a = b = s
        while a != (s | ex[a]):
            a = s | ex[a]
        while b != (s & ex[b]):
            b = s & ex[b]
        ef.append(a)
        eg.append(b)
    # Independent forward reachability for every nonempty initial set.
    reached = [0]
    for start in range(1, full + 1):
        seen = 0
        todo = start
        while todo:
            bit = todo & -todo
            seen |= bit
            todo = (todo | edges[bit.bit_length() - 1]) & ~seen
        reached.append(seen)
    return full, ex, ef, eg, reached


def enumerate_all(n):
    full = (1 << n) - 1
    out = Counter()
    for edges in product(range(1, full + 1), repeat=n):
        _, ex, ef, eg, reached = relations(edges)
        out["graphs"] += 1
        loops = sum(1 << i for i, x in enumerate(edges) if x & (1 << i))
        for s in range(full + 1):
            for initial in range(1, full + 1):
                need(
                    bool(reached[initial] & s) == bool(initial & ef[s]),
                    "dual for existence",
                )
        for e, h in product(range(full + 1), repeat=2):
            y, z = ef[e & h], ef[e & ~h]
            dead = full ^ ef[e]
            pos, neg, both = y & ~z, z & ~y, y & z
            need(y | z == ef[e] and pos + neg + both + dead == full, "partition")
            stalls = eg[full ^ e]
            if not (e & ex[full ^ e]):
                need(not (ef[dead] & ~stalls), "closed E")
            # First termination decides the outcome only if both outcomes persist.
            if not ((e & h & ex[full ^ (e & h)]) | (e & ~h & ex[full ^ (e & ~h)])):
                need(eg[full ^ (e & h)] == stalls | z, "eventual Y")
            for m in range(full + 1):
                outside = full ^ m

                for target in (full, y, z, both):
                    first = m & target
                    while first != (first | (outside & ex[first])):
                        first |= outside & ex[first]
                    entry = outside & ex[m & target]
                    need(ef[m & target] == first, "first")
                    need((first & outside) == (ef[entry] & outside), "entry")
                for initial in range(1, full + 1):
                    out["models"] += 1
                    if initial.bit_count() > 1:
                        out["multiple_initial"] += 1
                    hit = reached[initial] & m
                    universal = bool(hit) and not (hit & ~pos)
                    need(
                        universal
                        == (
                            bool(initial & ef[m])
                            and not (initial & ef[m & z])
                            and not (initial & ef[m & dead])
                        ),
                        "all M",
                    )
                    if hit and not (hit & (e | ~loops)):
                        need(not (hit & ~stalls), "idle")
                    if initial & m:
                        continue
                    out["initially_outside"] += 1
                    if hit & pos and not universal:
                        out["some_not_all"] += 1
                    if hit and initial & ~ef[m]:
                        out["some_initial_only"] += 1
                    if hit & stalls and not hit & ef[dead]:
                        out["nontermination_without_trap"] += 1
    return dict(out)


def audit(name, edges, initial, m, e, h):
    # State letters in each example denote individual states, not valuations.
    alphabet = list(edges)

    def bits(chars):
        return sum(1 << alphabet.index(c) for c in set(chars))

    full, ex, ef, eg, reached = relations([bits(edges[s]) for s in alphabet])
    i, m, e, h = map(bits, (initial, m, e, h))
    need(i and reached[i] == full, name)
    y, z = ef[e & h], ef[e & ~h]
    dead = full ^ ef[e]
    entry = m & bits("".join(ds for s, ds in edges.items() if not m & bits(s)))
    reached_without_m = i & ~m
    while True:
        more = bits(
            "".join(ds for s, ds in edges.items() if reached_without_m & bits(s))
        )
        if not more & ~(m | reached_without_m):
            break
        reached_without_m |= more & ~m
    first = (m & i) | (more & m)
    return {
        "initial_m": bool(i & m),
        "all_initial_reach_m": not i & ~ef[m],
        "some_initial_reaches_y_m": bool(i & ef[m & y]),
        "some_initial_reaches_z_m": bool(i & ef[m & z]),
        "same_initial_both": bool(i & ef[m & y] & ef[m & z]),
        "entry_both": bool(entry & y & z),
        "entry_y_only": bool(entry & y & ~z),
        "first_y_only": bool(first & y & ~z),
        "some_y_only": bool(m & y & ~z),
        "all_y_only": bool(m) and not m & (z | dead),
        "dead_m": bool(m & dead),
        "trap": bool(m & ef[dead]),
        "stall": bool(m & eg[full ^ e]),
        "e_closed": not e & ex[full ^ e],
        "terminal_outcome_stable": not (
            e & h & ex[full ^ (e & h)] or e & ~h & ex[full ^ (e & ~h)]
        ),
    }


EXAMPLES = {
    "idle": ({"i": "m", "m": "my", "y": "y"}, "i", "m", "y", "y"),
    "non_m_trap": ({"i": "m", "m": "qy", "q": "q", "y": "y"}, "i", "m", "y", "y"),
    "dead_m": ({"i": "m", "m": "ny", "n": "n", "y": "y"}, "i", "mn", "y", "y"),
    "later": (
        {"i": "m", "m": "nz", "n": "y", "y": "y", "z": "z"},
        "i",
        "mn",
        "yz",
        "y",
    ),
    "reentry": (
        {"i": "m", "m": "qz", "q": "n", "n": "y", "y": "y", "z": "z"},
        "i",
        "mn",
        "yz",
        "y",
    ),
    "one_start": (
        {"i": "mn", "m": "y", "n": "z", "y": "y", "z": "z"},
        "i",
        "mn",
        "yz",
        "y",
    ),
    "two_starts": (
        {"i": "m", "j": "n", "m": "y", "n": "z", "y": "y", "z": "z"},
        "ij",
        "mn",
        "yz",
        "y",
    ),
    "partial_start": ({"i": "m", "m": "y", "y": "y", "j": "j"}, "ij", "m", "y", "y"),
    "starts_inside": ({"m": "y", "y": "y"}, "m", "m", "y", "y"),
    "exit_terminal": ({"i": "m", "m": "y", "y": "q", "q": "q"}, "i", "m", "y", "yq"),
    "late_h": ({"i": "m", "m": "z", "z": "y", "y": "y"}, "i", "m", "yz", "y"),
}


def examples():
    r = {k: audit(k, *v) for k, v in EXAMPLES.items()}
    need(
        r["idle"]["all_y_only"] and r["idle"]["stall"] and not r["idle"]["trap"], "idle"
    )
    need(r["non_m_trap"]["all_y_only"] and r["non_m_trap"]["trap"], "non-M trap")
    for name in ("dead_m", "later"):
        need(r[name]["some_y_only"] and not r[name]["all_y_only"], name)
    need(r["dead_m"]["dead_m"] and not r["later"]["dead_m"], "strict")
    need(r["later"]["entry_both"] and not r["later"]["entry_y_only"], "later")
    need(r["reentry"]["entry_y_only"] and not r["reentry"]["first_y_only"], "reentry")
    need(
        r["one_start"]["same_initial_both"] and not r["one_start"]["entry_both"],
        "one start",
    )
    q = r["two_starts"]
    need(
        q["some_initial_reaches_y_m"]
        and q["some_initial_reaches_z_m"]
        and not q["same_initial_both"],
        "two starts",
    )
    need(
        r["partial_start"]["all_y_only"]
        and not r["partial_start"]["all_initial_reach_m"],
        "partial",
    )
    need(
        r["starts_inside"]["some_y_only"] and not r["starts_inside"]["entry_y_only"],
        "initial",
    )
    need(r["exit_terminal"]["trap"] and not r["exit_terminal"]["stall"], "not closed")
    need(
        r["late_h"]["entry_both"]
        and r["late_h"]["e_closed"]
        and not r["late_h"]["terminal_outcome_stable"],
        "late outcome",
    )
    return r


if __name__ == "__main__":
    measured = {
        "nodes": {str(n): enumerate_all(n) for n in range(1, 4)},
        "examples": examples(),
    }
    for n, result in measured["nodes"].items():
        size = int(n)
        graphs = (2**size - 1) ** size
        need(
            result["graphs"] == graphs
            and result["models"] == graphs * (2**size - 1) * 8**size,
            "coverage",
        )
    path = Path(__file__).with_name("counts.json")
    need(measured == json.loads(path.read_bytes()), "archive")
    print(measured["nodes"], len(measured["examples"]), "checked")
