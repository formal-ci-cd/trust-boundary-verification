"""Delete exactly one transition, without changing labels or losing totality."""

import sys
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v314"))
from finite314 import need, relations

# State masks ordered by their preservation law.
UP = {
    "restored",
    "seen",
    "stall",
    "same_initial",
    "both",
    "to_y",
    "to_z",
    "entry_both",
    "entry_to_y",
    "entry_to_z",
}
DOWN = {"safe", "all_af_y", "all_no_z", "all_can_never_end"}
MIXED = {
    "y_only",
    "z_only",
    "no_end",
    "trap",
    "entry_y_only",
    "entry_z_only",
    "entry_no_end",
    "all_conditional_y",
}


def truth(ops, m, e, h):
    full, ex, ef, eg, _ = ops
    y, z = ef[e & h], ef[e & ~h]
    dead = full ^ ef[e]
    out = {
        "restored": ef[h],
        "safe": full ^ ef[h],
        "seen": ef[m],
        "stall": ef[m & eg[full ^ e]],
        "trap": ef[m & ef[dead]],
        "all_af_y": full ^ ef[m & eg[full ^ (e & h)]],
        "all_no_z": full ^ ef[m & z],
        "all_can_never_end": full ^ ef[m & ef[e]],
        "all_conditional_y": full ^ ef[m & (z | dead)],
    }
    for label, p in (
        ("to_y", y),
        ("to_z", z),
        ("both", y & z),
        ("y_only", y & ~z),
        ("z_only", z & ~y),
        ("no_end", dead),
    ):
        out[label] = ef[m & p]
        out["entry_" + label] = ef[ex[m & p] & ~m]
    out["same_initial"] = out["to_y"] & out["to_z"]
    return out


def covers(edges):
    for i, mask in enumerate(edges):
        if mask.bit_count() > 1:
            for bit in range(len(edges)):
                if mask & (1 << bit):
                    yield edges[:i] + (mask ^ (1 << bit),) + edges[i + 1 :]


def exhaustive(n):
    options = range(1 << n)
    graphs = {g: relations(g) for g in product(range(1, 1 << n), repeat=n)}
    pairs = [(w, s) for w in graphs for s in covers(w)]
    for labels in product(options, repeat=3):
        records = {g: truth(ops, *labels) for g, ops in graphs.items()}
        for w, s in pairs:
            weak, strong = records[w], records[s]
            need(all(not (strong[k] & ~weak[k]) for k in UP), "up")
            need(all(not (weak[k] & ~strong[k]) for k in DOWN), "down")
            # Given end feasibility in S, universal conditional Y in W suffices.
            need(
                not (
                    weak["all_conditional_y"]
                    & ~strong["no_end"]
                    & ~strong["all_conditional_y"]
                ),
                "conditional",
            )
    return len(graphs), len(pairs), len(pairs) * 8**n


def labels(graph):
    names = list(graph)

    def mask(chars):
        return sum(1 << names.index(c) for c in set(chars))

    m = mask(set(names) & set("mn"))
    e = mask(set(names) & set("yz"))
    h = mask(set(names) & set("y"))
    return [mask(row) for row in graph.values()], m, e, h


def flags(graph):
    edges, m, e, h = labels(graph)
    return {k for k, v in truth(relations(edges), m, e, h).items() if v & 1}


def assumptions():
    edges, m, e, h = labels({"i": "m", "j": "j", "m": "y", "y": "y"})
    table = truth(relations(edges), m, e, h)
    initials = 0b11
    only_i = 0b01
    only_j = 0b10
    reach = table["restored"]
    need(initials & reach and not only_j & reach, "existence lost")
    need(initials & ~reach and not only_i & ~reach, "universal gained")
    changed = truth(relations(edges), m, e, 0)
    need(only_i & changed["safe"] and not only_i & table["safe"], "relabel")
    # Weak and strong agree even though a strictly intermediate model differs.
    models = [
        flags({"i": "m", "m": options, "y": "y", "z": "z"})
        for options in ("myz", "my", "m")
    ]
    for key in ("y_only", "entry_y_only", "all_conditional_y"):
        need([key in x for x in models] == [False, True, False], key)


def counterexamples():
    # i = initial, m/n = M, y/z = Y/Z, all other states unlabelled.
    comparisons = {
        "choose_y": ({"i": "m", "m": "yz", "y": "y", "z": "z"}, "m", "y"),
        "choose_z": ({"i": "m", "m": "yz", "y": "y", "z": "z"}, "m", "z"),
        "lose_y": ({"i": "m", "m": "my", "y": "y"}, "m", "m"),
        "lose_z": ({"i": "m", "m": "mz", "z": "z"}, "m", "m"),
        "prune_trap": ({"i": "mn", "m": "y", "n": "n", "y": "y"}, "i", "m"),
        "no_idle": ({"i": "m", "m": "my", "y": "y"}, "m", "y"),
        "lose_m": ({"i": "im", "m": "y", "y": "y"}, "i", "i"),
    }
    rise = set()
    fall = set()
    for name, (weak, node, after) in comparisons.items():
        strong = {**weak, node: after}
        need(set(after) < set(weak[node]), name)
        w, s = flags(weak), flags(strong)
        need(("seen" in s) == (name != "lose_m"), name)
        rise |= s - w
        fall |= w - s
        print(name, "added", sorted(s - w), "lost", sorted(w - s))
    need(rise & fall == MIXED, "two-way changes")
    need(not (rise & UP or fall & DOWN), "direction")
    # Both graphs have only i M Y^omega, i M Z^omega as label traces.
    joined = flags({"i": "m", "m": "yz", "y": "y", "z": "z"})
    split = flags({"i": "mn", "m": "y", "n": "z", "y": "y", "z": "z"})
    need("both" in joined - split and "same_initial" in joined & split, "branching")
    need(set(truth(relations([1]), 0, 0, 0)) == UP | DOWN | MIXED, "inventory")


if __name__ == "__main__":
    assumptions()
    counterexamples()
    counts = [exhaustive(n) for n in (1, 2, 3)]
    need(counts == [(1, 0, 0), (9, 12, 768), (343, 1323, 677376)], "inventory")
    print("graphs, covers, labelled covers", counts)
