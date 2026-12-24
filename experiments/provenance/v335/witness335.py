"""Finite countermodels. Letters p,m,n,d,f,y,z name states, not CI identifiers."""

from finite335 import closure, defects, need, observations


def system(edges, at, initial="p", idle=True):
    graph = {s: set(targets) | ({s} if idle else set()) for s, targets in edges.items()}
    need(set(graph) == set(at), "labels")
    return graph, set(initial), at


def diff(left, right):
    a, b = observations(*left), observations(*right)
    return {k: [x, b[k]] for k, x in a.items() if x != b[k]}


def weak_step(edges, s, action, silent="τ"):
    tau = {i: {t for a, t in row if a == silent} for i, row in edges.items()}
    before = closure(tau, {s})
    if action == silent:
        return before
    after = {t for i in before for a, t in edges[i] if a == action}
    return closure(tau, after)


def weak():
    # Both systems have the same labelled states. Each tau step preserves all atoms.
    at = {"p": "", "m": "AC", "n": "AC", "d": "ACD", "f": "ACD", "y": "AEHW", "z": "AE"}
    base = {
        "p": {("save", "m")},
        "m": {("τ", "n"), ("fail", "f")},
        "n": {("ok", "d")},
        "d": {("get", "y")},
        "f": {("skip", "z")},
        "y": set(),
        "z": set(),
    }
    for i, row in base.items():
        row.add(("τ", i))
    more = {**base, "p": base["p"] | {("save", "n")}}
    for left, right in ((base, more), (more, base)):
        for s, row in left.items():
            for action, t in row:
                need(action != "τ" or at[s] == at[t], "silent label")
                need(t in weak_step(right, s, action), "weak bisimulation by identity")

    def forget(edges):
        return system({i: {t for _, t in row} for i, row in edges.items()}, at)

    a, b = forget(base), forget(more)
    result = diff(a, b)
    need(result == {"C_entry_only_yes": [False, True]}, "weak counterexample")
    return result


def check_pair(left, right, h, expected):
    bad = defects(left, right, h)
    need(bad == set(expected), "certificate")
    return diff(left, right)


def witnesses():
    out = {"weak": weak()}
    at = {"p": "", "m": "AC", "n": "AC", "d": "ACD", "y": "AEHW"}
    base = {"p": "m", "m": "n", "n": "d", "d": "y", "y": "y"}
    shorter = {s: ("d" if s == "m" else t) for s, t in base.items() if s != "n"}
    small_labels = {s: at[s] for s in shorter}
    h = {s: ("m" if s == "n" else s) for s in base}
    a, b = system(base, at), system(shorter, small_labels)
    need(not check_pair(a, b, h, []), "no observational change")

    def nested_ex(system):
        graph, starts, labels = system
        # EF(!C & EX(C & EX D))
        return any(
            "C" not in labels[s] and "C" in labels[t] and "D" in labels[u]
            for s in closure(graph, starts)
            for t in graph[s]
            for u in graph[t]
        )

    out["nested_EX"] = [nested_ex(x) for x in (a, b)]
    need(out["nested_EX"] == [False, True], "extra EX")
    ended = system(shorter, small_labels, idle=False)
    delayed = system({**base, "n": "md"}, at, idle=False)
    out["divergence"] = check_pair(delayed, ended, h, ["divergence"])
    need(out["divergence"] == {"C_may_diverge": [True, False]}, "infinite pause")
    # The fate of the saved value is determined by a hidden initial bit.
    at = {
        "p": "",
        "q": "",
        "m": "AC",
        "n": "AC",
        "d": "ACD",
        "f": "ACD",
        "y": "AEHW",
        "z": "AE",
    }
    split = {
        "p": "m",
        "q": "n",
        "m": "d",
        "n": "f",
        "d": "y",
        "f": "z",
        "y": "y",
        "z": "z",
    }
    joined = {s: ("df" if s == "m" else t) for s, t in split.items() if s not in "qn"}
    h = {s: {"q": "p", "n": "m"}.get(s, s) for s in split}
    left = system(split, at, "pq")
    right = system(joined, {s: at[s] for s in joined})
    out["hidden"] = check_pair(left, right, h, ["exit"])
    need(
        out["hidden"]["C_branch"] == [False, True]
        and "C_yes" not in out["hidden"]
        and "C_no" not in out["hidden"],
        "joint",
    )
    identity = {s: s for s in split}
    out["initial"] = check_pair(left, system(split, at), identity, ["initial"])
    need(out["initial"]["C_no"] == [True, False], "missing start")
    out["permission"] = check_pair(
        left, system(split, {**at, "y": "AEH"}, "pq"), identity, ["label"]
    )
    need(out["permission"] == {"restored_contents_write": [True, False]}, "write")
    return out


if __name__ == "__main__":
    print(witnesses())
