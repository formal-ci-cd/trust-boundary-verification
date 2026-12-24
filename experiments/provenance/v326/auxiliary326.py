"""Finite graph controls for progress-only auxiliary jobs and run barriers."""

from collections import Counter
from itertools import product


def need(ok, label):
    if not ok:
        raise ValueError(label)


def outcomes(graph, initial, c, d, e, h):
    states = set(graph)
    need(
        initial in states and all(row and row <= states for row in graph.values()),
        "total",
    )
    reach = {initial}
    while (new := set.union(*(graph[s] for s in reach))) - reach:
        reach |= new

    def ef(target):
        seen = set(target)
        while (prev := {s for s, row in graph.items() if seen & row}) - seen:
            seen |= prev
        return seen

    def eg(target):
        seen = set(target)
        while (good := {s for s in seen if graph[s] & seen}) != seen:
            seen = good
        return seen

    y, z = ef(e & h), ef(e - h)
    dead = states - ef(e)
    flags = {
        "hit": bool(reach & h),
        "C_without_D": bool(reach & (c - d)),
        "EX_D": bool(graph[initial] & d),
    }
    for stage, m in (("C", c), ("D", d)):
        # Last transition may be preceded by arbitrary preparation outside M.
        entry = {t for s in reach - m for t in graph[s] if t in m}
        at = m & reach
        for key, p in (("Y", y - z), ("Z", z - y), ("both", y & z), ("dead", dead)):
            flags[stage + "_any_" + key] = bool(at & p)
            flags[stage + "_entry_" + key] = bool(entry & p)
        flags[stage + "_seen"] = bool(at)
        flags[stage + "_trap"] = bool(at & ef(dead))
        flags[stage + "_stall"] = bool(at & eg(states - e))
        flags[stage + "_all_y"] = bool(at) and at <= y - z
        flags[stage + "_must_y"] = bool(at) and not (at & eg(states - (e & h)))
    return flags


# Core 0 = initial, 1 = saved but sender active, 2/3 = sender finished,
# 4/5 = recipient finished with and without receipt. Final auxiliary state is last.
def compose(core, aux, start=0):
    done = len(aux) - 1
    g = {}
    for x, a in product(range(len(core)), range(len(aux))):
        out = {(x, a)} | {(x, b) for b in aux[a]}
        out.update((v, a) for v in core[x] if v < 4 or a == done)
        g[x, a] = out
    c = {s for s in g if s[0] in (1, 2, 3)}
    d = {s for s in c if s[0] in (2, 3) and s[1] == done}
    e = {(4, done), (5, done)}
    h = {(4, done)}
    return outcomes(g, (start, 0), c, d, e, h)


BIT = ({1}, set())
DROP = (set(),)
AUX = {
    "chain": ({1}, {2}, set()),
    "parallel": ({1, 2}, {3}, {3}, set()),
    "retry": ({1}, {0, 2}, set()),
}


def subsets(*values):
    return [
        {v for v, b in zip(values, mask, strict=True) if b}
        for mask in product((0, 1), repeat=len(values))
    ]


def changed(a, b):
    need(a.keys() == b.keys(), "keys")
    return {k for k in a if a[k] != b[k]}


def sweep():
    counts = Counter()
    for a, b, f, g in product(
        subsets(1, 2, 3), subsets(2, 3), subsets(4, 5), subsets(4, 5)
    ):
        core = [a, b, f, g, set(), set()]
        bit = compose(core, BIT)
        drop = compose(core, DROP)
        counts["cores"] += 1
        for name, aux in AUX.items():
            full = compose(core, aux)
            need(not changed(full, bit), name)
            need(changed(full, drop) <= {"C_without_D", "EX_D"}, name)
            counts["comparisons"] += 1
            counts["saved_and_sender_not_done_changed"] += (
                full["C_without_D"] != drop["C_without_D"]
            )
            counts["ex_d_changed"] += full["EX_D"] != drop["EX_D"]
            counts["seen_C"] += full["C_seen"]
            counts["seen_D"] += full["D_seen"]
            counts["dead_C"] += full["C_any_dead"]
            counts["branching_C"] += full["C_any_both"]
    need(
        len(full) == 29
        and counts
        == {
            "comparisons": 1536,
            "seen_C": 1344,
            "seen_D": 1296,
            "ex_d_changed": 1152,
            "dead_C": 588,
            "saved_and_sender_not_done_changed": 576,
            "cores": 512,
            "branching_C": 465,
        },
        "inventory",
    )
    return counts


def examples():
    linear = [{2}, set(), {4}, set(), set(), set()]
    full = compose(linear, AUX["chain"])
    short = compose(linear, DROP)
    need(full["C_without_D"] and not short["C_without_D"], "phase")
    # A fixed barrier is not transparent to an isolated EX query.
    full = compose(linear, AUX["chain"], start=2)
    bit = compose(linear, BIT, start=2)
    need(changed(full, bit) == {"EX_D"} and bit["EX_D"], "one step")

    # An auxiliary branch can block the barrier forever after an irreversible choice.
    blocked = compose(linear, ({1, 2}, set(), set()))
    need(blocked["C_any_dead"] and blocked["C_trap"] and not short["C_trap"], "blocked")

    # Each of two auxiliary jobs can finish, but a shared resource prevents both.
    separate = compose(linear, ({1, 2}, set(), set(), set()))
    need(
        not separate["hit"] and not separate["D_seen"] and short["hit"], "joint barrier"
    )

    # Sender already done, but another visible transition may run before release.
    moving = [{2}, set(), {3, 5}, {4}, set(), set()]
    full = compose(moving, AUX["parallel"])
    bit = compose(moving, BIT)
    drop = compose(moving, DROP)
    need(not changed(full, bit), "keep barrier")
    need(
        changed(full, drop) == {"C_without_D", "EX_D", "D_entry_Y"},
        "delayed activation",
    )
    need(
        full["D_entry_Y"]
        and not drop["D_entry_Y"]
        and full["D_any_Y"]
        and drop["D_any_Y"],
        "delay",
    )

    # A possible failed completion changes which receiver is enabled.
    g = {"i": {"i", "m"}, "m": {"m", "y", "z"}, "y": {"y"}, "z": {"z"}}

    def test(edges):
        return outcomes(edges, "i", {"m"}, set(), {"y", "z"}, {"y"})

    choice = test(g)
    simplified = test({**g, "m": {"m", "y"}})
    need(
        choice["C_any_both"] and simplified["C_all_y"] and not choice["C_all_y"],
        "failure",
    )

    # Removing every idle step need not preserve an infinite internal execution.
    loop = test({**g, "m": {"q", "y"}, "q": {"m"}})
    advance = test({**g, "m": {"y"}})
    need(loop["C_stall"] and advance["C_must_y"] and not loop["C_must_y"], "idle")


if __name__ == "__main__":
    examples()
    print(sweep())
