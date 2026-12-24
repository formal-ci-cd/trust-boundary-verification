"""Check projection fibres and the 29 observation predicates on small total systems."""

from collections import Counter
from itertools import combinations, product


def need(ok, why):
    if not ok:
        raise ValueError(why)


def closure(graph, seeds):
    reached = set(seeds)
    work = list(reached)
    while work:
        for t in graph[work.pop()]:
            if t not in reached:
                reached.add(t)
                work.append(t)
    return reached


def reverse(graph):
    back = {s: set() for s in graph}
    for s, row in graph.items():
        need(row, "non-total")
        for t in row:
            back[t].add(s)
    return back


def eg(graph, keep):
    alive = set(keep)
    while True:
        smaller = {s for s in alive if graph[s] & alive}
        if smaller == alive:
            return alive
        alive = smaller


def observations(graph, initial, labels):
    """Return positive existence tests, i.e. the falsity of the AG prohibitions."""
    back = reverse(graph)
    states = set(graph)
    reached = closure(graph, initial)

    def atom(a):
        return {s for s in states if a in labels[s]}

    def hit(p):
        return bool(reached & p)

    def ef(p):
        return closure(back, p)

    terminal = atom("E")
    y, z = ef(terminal & atom("H")), ef(terminal - atom("H"))
    dead = states - ef(terminal)
    out = {
        "available": hit(atom("A")),
        "restored": hit(atom("H")),
        "restored_contents_write": hit(atom("W")),
    }
    for m in ("C", "D"):
        region = atom(m)
        entry = {t for s in reached - region for t in graph[s] if t in region}
        out[m] = hit(region)
        out[m + "_yes"] = hit(region & y)
        out[m + "_no"] = hit(region & z)
        out[m + "_may_block"] = hit(region & ef(dead))
        out[m + "_may_diverge"] = hit(region & eg(graph, states - terminal))
        for key, p in (
            ("only_yes", y - z),
            ("only_no", z - y),
            ("branch", y & z),
            ("stuck", dead),
        ):
            out[m + "_" + key] = hit(region & p)
            out[m + "_entry_" + key] = bool(entry & p)
    need(len(out) == 29, "cardinality")
    return out


def defects(f, g, h):
    """For every reachable full state, compare exits *from that state*, plus infinite stutter."""
    graph, initial, labels = f
    small, roots, visible = g
    if {h[s] for s in initial} != set(roots):
        return {"initial"}
    seen = closure(graph, initial)
    reverse(small)
    reverse(graph)
    failures = set()
    internal = {s: {t for t in graph[s] if h[t] == h[s]} for s in seen}
    exits = {s: {h[t] for t in graph[s] if h[t] != h[s]} for s in seen}
    loops = eg(internal, seen)
    # Saturate via paths that never leave the current projection before the exit edge.
    changed = True
    while changed:
        changed = False
        for s, neighbours in internal.items():
            n = len(exits[s])
            for t in neighbours:
                exits[s].update(exits[t])
            changed |= n != len(exits[s])
    for s in seen:
        k = h[s]
        if labels[s] != visible[k]:
            failures.add("label")
        if exits[s] != small[k] - {k}:
            failures.add("exit")
        if (s in loops) != (k in small[k]):
            failures.add("divergence")
    return failures


def auxiliary(n, dependencies):
    """Waiting, local write, upload, done. A waiting job can advance only after its parents."""
    start = (0,) * n
    work = [start]
    graph = {}
    while work:
        a = work.pop()
        if a in graph:
            continue
        row = set()
        for j in range(n):
            if a[j] == 3 or (
                a[j] == 0 and any(a[i] != 3 for i, k in dependencies if k == j)
            ):
                continue
            row.add(a[:j] + (a[j] + 1,) + a[j + 1 :])
        graph[a] = row
        work.extend(row)
    return graph, start, (3,) * n


def compose(mask, write, aux):
    """A finite core with visible choice, replacement, skipped receipt, and stalls."""
    helpers, start, end = aux
    # N starts, M has the observed generation, T has finished the main producer.
    # X has no current generation; Y, Z, Q are terminal, only Y has received it.
    edges = [("N", "M"), ("N", "X"), ("M", "T"), ("M", "X"), ("T", "Y"), ("T", "Z")]
    enabled = {pair for i, pair in enumerate(edges) if mask & (1 << i)} | {("X", "Q")}
    graph = {}
    labels = {}
    for x, a in product("NMTXYZQ", helpers):
        outgoing = {(x, a)} | {(x, t) for t in helpers[a]}
        outgoing.update(
            (y, a) for s, y in enabled if s == x and (y not in "YZQ" or a == end)
        )
        graph[x, a] = outgoing
        symbols = set()
        if x in "MTYZ":
            symbols.add("A")
        if x in "MT":
            symbols.add("C")
        if x == "T" and a == end:
            symbols.add("D")
        if x in "YZQ":
            symbols.add("E")
        if x == "Y":
            symbols.add("H")
        if x == "Y" and write:
            symbols.add("W")
        labels[x, a] = frozenset(symbols)
    return graph, {("N", start)}, labels


def sweep():
    dags = []
    for n in (1, 2, 3):
        possible = list(combinations(range(n), 2))
        for flags in product((False, True), repeat=len(possible)):
            dags.append(
                auxiliary(
                    n, [edge for edge, f in zip(possible, flags, strict=True) if f]
                )
            )
    counts = Counter()
    positives = Counter()
    bit = ({0: {1}, 1: set()}, 0, 1)
    for mask, write in product(range(64), (False, True)):
        reduced = compose(mask, write, bit)
        small = observations(*reduced)
        for aux in dags:
            full = compose(mask, write, aux)
            h = {(x, a): (x, int(a == aux[2])) for x, a in full[0]}
            need(not defects(full, reduced, h), "projection")
            answers = observations(*full)
            need(answers == small, "29 observations")
            counts.update(
                pairs=1,
                questions=len(answers),
                reachable_states=len(closure(full[0], full[1])),
            )
            positives.update(answers)
    need(counts["pairs"] == 1408 and counts["questions"] == 40832, "panel")
    return {"totals": dict(counts), "positive": dict(positives)}


if __name__ == "__main__":
    print(sweep())
