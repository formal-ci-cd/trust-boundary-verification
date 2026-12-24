"""Exact projected counting for one restricted, checked NuSMV DOT representation."""

import re
from collections import Counter, defaultdict
from itertools import product
from math import prod


def need(ok, why):
    if not ok:
        raise ValueError(why)


def parse(text):
    # This version exports an ADD with explicit leaf values, not complemented edges.
    ranks = {}
    rank = None
    edges = defaultdict(dict)
    leaves = {}
    roots = {}
    for line in text.splitlines():
        if m := re.fullmatch(r'\{ rank = same; " ([\w.]+) ";', line):
            rank = m[1]
        elif m := re.fullmatch(r'"([0-9a-fA-F]+)";', line):
            need(rank is not None and m[1] not in ranks, "rank")
            ranks[m[1]] = rank
        elif m := re.fullmatch(
            r'"  (\w+)  " -> "([0-9a-fA-F]+)" \[style = solid\];', line
        ):
            need(m[1] not in roots, "root")
            roots[m[1]] = m[2]
        elif m := re.fullmatch(
            r'"([0-9a-fA-F]+)" -> "([0-9a-fA-F]+)"( \[style = dashed\])?;', line
        ):
            bit = int(not m[3])
            need(bit not in edges[m[1]], "duplicate branch")
            edges[m[1]][bit] = m[2]
        elif m := re.fullmatch(r'"([0-9a-fA-F]+)" \[label = "([\w-]+)"\];', line):
            need(leaves.setdefault(m[1], m[2]) == m[2], "leaf")
        elif line == "}" or line.startswith('{ rank = same; "CONST NODES"'):
            rank = None
        elif re.match(r'^"[0-9a-fA-F]+" ->', line) or "style = dotted" in line:
            raise ValueError("unexpected edge type")
    need(
        roots
        and leaves
        and ranks.keys() == edges.keys()
        and not ranks.keys() & leaves.keys(),
        "incomplete graph",
    )
    for k, links in edges.items():
        need(
            links.keys() == {0, 1}
            and all(x in ranks or x in leaves for x in links.values()),
            k,
        )
    return ranks, edges, leaves, roots


def pack(text, order, keys):
    ranks, edges, leaves, roots = parse(text)
    need(
        set(roots) == set(keys)
        and len(order) == len(set(order))
        and set(ranks.values()) <= set(order),
        "labels",
    )
    # Number nodes by discovery, not addresses. -1,-2,... identify terminals.
    values = sorted(set(leaves.values()))
    numbers = {node: -1 - values.index(v) for node, v in leaves.items()}
    jobs = []
    positions = {s: i for i, s in enumerate(order)}

    def get(node):
        if node not in numbers:
            numbers[node] = len(jobs)
            jobs.append(node)
        return numbers[node]

    start = [get(roots[k]) for k in keys]
    table = []
    for node in jobs:
        slot = positions[ranks[node]]
        record = [slot]
        for bit in (0, 1):
            child = edges[node][bit]
            need(child in leaves or positions[ranks[child]] > slot, "cycle or rank")
            record.append(get(child))
        table.append(record)
    need(len(table) == len(ranks), "unreachable vertices")
    return values, start, table


def grouped(order):
    ranges = {}
    for i, bit in enumerate(order):
        name = bit.split(".")[0]
        ranges.setdefault(name, []).append(i)
    start = end = 0
    while start < len(order):
        variables = {}
        while end >= start and end < len(order):
            name = order[end].split(".")[0]
            variables[name] = ranges[name]
            end += 1
            if end > max(t[-1] for t in variables.values()):
                break
        need(end - start <= 12, "overlapping block too wide")
        yield start, end, variables
        start = end


def follow(table, node, vector, start):
    while node >= 0:
        slot, low, high = table[node]
        need(slot >= start, "order skipped")
        if slot >= start + len(vector):
            break
        node = high if vector[slot - start] else low
    return node


def decoder(name, labels, text, order):
    if text is None:
        need(labels == ["FALSE", "TRUE"] and order == [name], name)
        return [0, 1]
    values, [root], table = pack(text, order, [name])
    need(values == sorted(labels), name)
    codes = [-follow(table, root, x, 0) - 1 for x in product((0, 1), repeat=len(order))]
    need(set(codes) == set(range(len(values))), "encoding")
    return codes


def blocks(order, domains):
    for start, end, variables in grouped(order):
        groups = defaultdict(list)
        for vector in product((0, 1), repeat=end - start):
            output = []
            for name, indices in variables.items():
                bits = 0
                for i in indices:
                    bits = 2 * bits + vector[i - start]
                output.append(domains[name][bits])
            groups[tuple(output)].append(vector)
        size = prod(len(set(domains[name])) for name in variables)
        need(len(groups) == size, "domain")
        yield start, end, list(groups.values())


def count(table, root, chunks):
    # A logical prefix can admit several binary encodings. The residual set is
    # their disjunction. Count distinct prefixes, never paths through this set.
    if root == -1:
        return 0, 0
    live = Counter({frozenset([root]): 1})
    peak = 1
    for start, end, groups in chunks:
        nxt = Counter()
        for sources, mass in live.items():
            if all(n < 0 or table[n][0] >= end for n in sources):
                nxt[sources] += len(groups) * mass
                continue
            for alts in groups:
                dest = {follow(table, n, v, start) for v in alts for n in sources}
                dest.discard(-1)
                if dest:
                    nxt[frozenset({-2} if -2 in dest else dest)] += mass
        live = nxt
        peak = max(peak, len(live))
    need(all(state == frozenset({-2}) for state in live), "nonterminal")
    return sum(live.values()), peak


def measure(record):
    order, domains, values, roots, table = record
    need(values == ["FALSE", "TRUE"] and len(roots) == 2, "state predicates")
    need(
        set(domains) == {v.split(".")[0] for v in order}
        and len(set(order)) == len(order),
        "scope",
    )
    for _, _, variables in grouped(order):
        for name, s in variables.items():
            d = domains[name]
            need(len(d) == 2 ** len(s) and set(d) == set(range(max(d) + 1)), name)
    for level, lo, hi in table:
        need(
            0 <= level < len(order)
            and all(
                -2 <= t < len(table) and (t < 0 or table[t][0] > level)
                for t in (lo, hi)
            ),
            "node",
        )
    need(all(-2 <= r < len(table) for r in roots), "root")
    chunk = list(blocks(order, domains))
    raw = [(i, i + 1, [[(0,)], [(1,)]]) for i in range(len(order))]
    out = {
        "bits": len(order),
        "max_block": max(e - s for s, e, _ in chunk),
        "nodes": len(table),
        "domain": str(prod(len(g) for _, _, g in chunk)),
    }
    for name, root in zip(("initial", "reachable"), roots, strict=True):
        value, peak = count(table, root, chunk)
        out[name] = str(value)
        out[name + "_peak"] = peak
        out[name + "_bitstrings"] = str(count(table, root, raw)[0])
    return out
