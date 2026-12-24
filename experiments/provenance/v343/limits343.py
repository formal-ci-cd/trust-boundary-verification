"""Small labelled graphs separating properties of states, edges and words."""

from itertools import groupby, pairwise

from audit343 import EDGES, check, prefixes


def graph(*paths):
    # Node names have a single-letter observable and an optional hidden suffix.
    # Add a self-loop at every node. All other edges form a DAG.
    out = {}
    for path in paths:
        nodes = path.split()
        for u in nodes:
            out.setdefault(u, {u})
        for u, v in pairwise(nodes):
            out[u].add(v)
    return out


def paths(g, source="0"):
    yield source[0]
    for v in g[source] - {source}:
        for suffix in paths(g, v):
            yield source[0] + suffix


def edges(g):
    return {u[0] + v[0] for u, adj in g.items() for v in adj if u[0] != v[0]}


def words(g):
    return {"".join(c for c, _ in groupby(w)) for w in paths(g)}


def branch(g):
    return any({"6", "7"} <= {w[-1] for w in paths(g, s)} for s in g if s[0] in "12")


def next_not_c(g):
    return all(v[0] not in "12" for v in g["0"])


def main():
    # Same labels and projected edges, but merging the two m nodes invents paths.
    distinct = graph("0 a m1 y", "0 b m2 z")
    merged = graph("0 a m y", "0 b m z")
    check(edges(distinct) == edges(merged), "same adjacency")
    check(
        words(distinct) < words(merged)
        and words(merged) - words(distinct) == {"0amz", "0bmy"},
        "spurious paths",
    )

    # Here 6 and 7 stand for opposite terminal outcomes. A hidden choice
    # either has or has not been made upon entering C (labels 1 and 2).
    late = graph("0 1 2 3 4 6", "3 6", "3 5 7", "3 7")
    early = graph("0 1a 2a 3a 4 6", "3a 6", "0 1b 2b 3b 5 7", "3b 7")
    delay = graph("0 0x 1 2 3 4 6", "3 6", "3 5 7", "3 7")
    for g in (early, late, delay):
        check(
            edges(g) == set(EDGES) and words(g) == set(prefixes()), "v342 certificate"
        )
    check(not branch(early) and branch(late), "same words, different branching")
    check(not next_not_c(late) and next_not_c(delay), "X can distinguish")
    print("3 separations checked: merged histories, CTL branch, LTL next")


if __name__ == "__main__":
    main()
