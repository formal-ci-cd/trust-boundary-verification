"""Finite-graph semantics for spot checks and all 256 families of possible entry sets."""

from basis475 import expand, names

OBJ = "object_19"
TYPES = {
    "": "stuck", "G": "exact_gain", "P": "exact_plain", "M": "exact_missing",
    "GP": "exact_gain_plain", "GM": "exact_gain_missing",
    "PM": "exact_plain_missing", "GPM": "three",
}
OLD = {"G": "gain", "P": "plain", "M": "missing", "GP": "both_received",
       "GM": "gain_missing", "PM": "plain_missing"}


def need(ok, message):
    if not ok:
        raise AssertionError(message)


def example(types, separate=False):
    # One entry per exact set. Empty type loops without reaching an end.
    edges = {c: {c} for c in "GPM"}
    checkpoints = {"at" + t for t in types}
    for t in types:
        edges["at" + t] = set(t) or {"at" + t}
    if separate and checkpoints:
        initial = {"root" + x for x in checkpoints}
        edges.update({"root" + x: {x} for x in checkpoints})
    else:
        initial = {"root"}
        edges["root"] = checkpoints or initial
    return initial, edges, checkpoints


def point(base, initial, edges, checkpoint):
    def reach(start):
        seen = set()
        todo = [start]
        while todo:
            v = todo.pop()
            if v not in seen:
                seen.add(v)
                todo.extend(edges[v])
        return seen

    future = {v: reach(v) for v in edges}
    visible = set().union(*(future[i] for i in initial))
    entries = {v for u in visible - checkpoint for v in edges[u] if v in checkpoint}
    finals = set("GPM")
    groups = [future[v] & finals for v in entries]
    direct = {base: not bool(visible & checkpoint)}
    direct[base + "_same_initial"] = not any(
        all(any(c in future[v] for v in future[i] & checkpoint) for c in "GP")
        for i in initial
    )
    for labels, suffix in TYPES.items():
        direct[base + "_entry_" + suffix] = set(labels) not in groups
    for labels, suffix in OLD.items():
        direct[base + "_entry_" + suffix] = not any(
            all(c in future[v] for c in labels) for v in entries
        )
    return direct


def verify(graph, sent):
    initial, edges, saved = graph
    base = f"no_delivery_{OBJ}_"
    truth = point(base + "saved", initial, edges, saved)
    truth.update(point(base + "sent", initial, edges, sent))
    selected = names(OBJ)
    need(len(set(selected)) == len(selected) == 20 and len(truth) == 32, "names")
    original = {n: truth[n] for n in reversed(selected)}
    subset = original.copy()
    result = expand(OBJ, subset)
    need(truth == result and subset == original, ("expansion", graph))
    return subset, result


def test():
    for pattern in range(256):
        group = [t for j, t in enumerate(TYPES) if pattern & (1 << j)]
        graph = example(group)
        verify(graph, graph[2])
        verify(graph, set())
    a, b = "no_delivery_object_19_saved", "no_delivery_object_19_sent"
    selected, absent = verify(example([]), set())
    _, stuck = verify(example([""]), set())
    need(absent[a] and not stuck[a] and not stuck[a + "_entry_stuck"], "empty")
    _, at_start = verify(({"r"}, {"r": {"r"}}, {"r"}), set())
    need(not at_start[a] and at_start[a + "_entry_stuck"], "no predecessor")
    need([k for k in absent if absent[k] != at_start[k]] == [a], "need reach")
    _, common = verify(example(["G", "P"]), set())
    _, separate = verify(example(["G", "P"], separate=True), set())
    need(not common[a + "_same_initial"] and separate[a + "_same_initial"], "initial")
    need([k for k in common if common[k] != separate[k]] == [a + "_same_initial"], "shared")
    need(not common[a + "_entry_gain"] and not common[a + "_entry_plain"]
         and common[a + "_entry_both_received"], "separate entries")
    _, both = verify(example(["GP"]), set())
    need(not both[a + "_entry_both_received"] and both[b + "_entry_both_received"], "phase")

    # Omit any one exact bit. The other selected answers can all be unchanged.
    full, _ = verify(example(TYPES), set())
    for t, suffix in TYPES.items():
        partial, _ = verify(example(set(TYPES) - {t}), set())
        need([k for k in full if full[k] != partial[k]] == [a + "_entry_" + suffix], t)

    for obj, bad in (
        (OBJ, {}), (OBJ, {**selected, "extra": True}), ("object_2", selected),
        (OBJ, {**selected, a: 1}), (OBJ, {**selected, b: None}),
        ("object_01", selected), ("object_1\n", selected),
    ):
        try:
            expand(obj, bad)
        except ValueError:
            continue
        raise AssertionError(("invalid input accepted", obj, bad))
    print("256 families per phase, separated initial states, empty and absent entries, invalid input: OK")


if __name__ == "__main__":
    test()
