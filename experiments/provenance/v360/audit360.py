"""Recount logical states from the public two-root ROBDDs by single-field restriction."""

import gzip
import json
import re
from collections import Counter, defaultdict
from hashlib import sha256
from math import prod
from pathlib import Path

V = Path(__file__).resolve().parents[1]
FALSE, TRUE = -1, -2
# These are the state-name families of this panel, not a general declaration parser.
STATE = re.compile(
    r"(?:activity|base_branch|head_branch|default_branch|fork|workflow_present)_r\d+"
    r"|repository_default_(?:branch|write)|send_write_tokens|(?:event|conclusion)_literals"
    r"|(?:pc|cancelled|had_failure)_j\d+|(?:outcome|conclusion)_j\d+_s\d+"
    r"|file_j\d+_v[0-9a-f]+(?:_shared|_untrusted)?"
    r"|object_\d+(?:_untrusted|_member_v[0-9a-f]+_(?:present|untrusted))?"
    r"|object_receipt_\d+(?:_pr_restored|_untrusted)?|observed_use_\d+(?:_privileged)?"
    r"|transfer|untrusted_(?:saved|transfer|use)|privileged_untrusted_(?:download|use)"
    r"|possible_privileged_untrusted_use"
)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def distinct(pairs):
    out = dict(pairs)
    require(len(out) == len(pairs), "duplicate JSON key")
    return out


def schema(order, codes):
    require(order and len(set(order)) == len(order), "duplicate or missing bits")
    groups = defaultdict(list)
    for index, bit in enumerate(order):
        groups[bit.partition(".")[0]].append(index)
    require(groups.keys() == codes.keys(), "missing or extra decoder")
    for name, slots in groups.items():
        table = codes[name]
        labels = {order[s] for s in slots}
        if name in labels:
            require(len(slots) == 1 and table == [0, 1], "boolean")
        else:
            require(labels == {f"{name}.{i}" for i in range(len(slots))}, "suffix")
        require(
            len(table) == 1 << len(slots)
            and all(type(k) is int for k in table)
            and len(set(table)) >= 2
            and set(table) == set(range(len(set(table)))),
            "incomplete codes",
        )
    return groups


class Diagram:
    def __init__(self, order, roots, table):
        self.n = len(order)
        self.nodes = [tuple(t) for t in table]
        self.ids = {t: i for i, t in enumerate(self.nodes)}
        self.unions = {}
        require(len(self.ids) == len(table) and len(roots) == 2, "diagram shape")
        seen = set()
        todo = list(roots)
        while todo:
            node = todo.pop()
            require(type(node) is int and -2 <= node < len(table), "invalid node")
            if node < 0 or node in seen:
                continue
            seen.add(node)
            level, a, b = self.nodes[node]
            require(type(level) is int and 0 <= level < self.n and a != b, "node")
            for child in (a, b):
                require(type(child) is int and -2 <= child < len(table), "child")
                require(self.rank(child) > level, "unordered edge")
                todo.append(child)
        require(len(seen) == len(table), "uncovered nodes")
        require(self.implies(*roots), "init outside reach")

    def rank(self, node):
        return self.n if node < 0 else self.nodes[node][0]

    def branches(self, node, level):
        return self.nodes[node][1:] if self.rank(node) == level else (node, node)

    def implies(self, left, right):
        todo = [(left, right)]
        seen = set()
        while todo:
            a, b = todo.pop()
            if (a, b) in seen or a == b or a == FALSE or b == TRUE:
                continue
            if a == TRUE or b == FALSE:
                return False
            seen.add((a, b))
            level = min(self.rank(a), self.rank(b))
            todo.extend(
                zip(self.branches(a, level), self.branches(b, level), strict=True)
            )
        return True

    def intern(self, level, a, b):
        if a == b:
            return a
        t = (level, a, b)
        if t not in self.ids:
            self.ids[t] = len(self.nodes)
            self.nodes.append(t)
        return self.ids[t]

    def union(self, x, y):
        if x == y or y == FALSE or x == TRUE:
            return x
        if x == FALSE or y == TRUE:
            return y
        key = min(x, y), max(x, y)
        if key not in self.unions:
            level = min(self.rank(x), self.rank(y))
            a, b = self.branches(x, level)
            c, d = self.branches(y, level)
            self.unions[key] = self.intern(level, self.union(a, c), self.union(b, d))
        return self.unions[key]

    def restrict(self, node, slots, bits):
        # Other fields (including bits between two bits of this field) remain free.
        if self.rank(node) > slots[-1]:
            return node
        level, a, b = self.nodes[node]
        if level in bits:
            return self.restrict(b if bits[level] else a, slots, bits)
        return self.intern(
            level, self.restrict(a, slots, bits), self.restrict(b, slots, bits)
        )

    def logical(self, root, groups, codes):
        current = {root: 1}
        for name, slots in groups.items():
            nxt = Counter()
            size = len(set(codes[name]))
            for node, multiplicity in current.items():
                if self.rank(node) > slots[-1]:
                    nxt[node] += multiplicity * size
                    continue
                alternatives = [FALSE] * size
                for code, label in enumerate(codes[name]):
                    bits = {s: (code >> i) & 1 for i, s in enumerate(reversed(slots))}
                    tail = self.restrict(node, slots, bits)
                    alternatives[label] = self.union(alternatives[label], tail)
                for tail in alternatives:
                    if tail != FALSE:
                        nxt[tail] += multiplicity
            current = nxt
        require(set(current) <= {TRUE, FALSE}, "remaining bit")
        return current.get(TRUE, 0)

    def binary(self, roots):
        weights = {FALSE: 0, TRUE: 1}
        for i in sorted(range(len(self.nodes)), key=self.rank, reverse=True):
            level, a, b = self.nodes[i]
            weights[i] = sum(weights[c] << (self.rank(c) - level - 1) for c in (a, b))
        return [weights[r] << self.rank(r) for r in roots]


def recount(record):
    order, codes, terminals, roots, table = record
    require(terminals == ["FALSE", "TRUE"], "terminals")
    groups = schema(order, codes)
    graph = Diagram(order, roots, table)
    binary = graph.binary(roots)
    logical = [graph.logical(root, groups, codes) for root in roots]
    union_pairs = len(graph.unions)
    used = {order[row[0]].partition(".")[0] for row in table}
    free = {name: len(set(codes[name])) for name in sorted(groups.keys() - used)}
    helpers = {"event_literals", "conclusion_literals"} & groups.keys()
    require(helpers <= free.keys(), "helper tested in diagram")

    def project(omit):
        kept = {name: bits for name, bits in groups.items() if name not in omit}
        factor = prod(free[k] for k in omit)
        pair = [graph.logical(root, kept, codes) for root in roots]
        require([count * factor for count in pair] == logical, "free-field factor")
        return [str(count) for count in pair]

    domain = prod(len(set(labels)) for labels in codes.values())
    require(0 < logical[0] <= logical[1] <= domain, "logical bounds")
    require(
        all(x <= y for x, y in zip(logical, binary, strict=True)), "projection bounds"
    )
    return {
        "initial": str(logical[0]),
        "reachable": str(logical[1]),
        "initial_bitstrings": str(binary[0]),
        "reachable_bitstrings": str(binary[1]),
        "domain": str(domain),
        "bits": len(order),
        "fields": len(groups),
        "aliases": sum(len(v) > len(set(v)) for v in codes.values()),
        "interleaved": sum(s[-1] - s[0] + 1 > len(s) for s in groups.values()),
        "nodes": len(table),
        "bits_without_node": len(order) - len({r[0] for r in table}),
        "nontrivial_union_pairs": union_pairs,
        "free_fields": free,
        "without_literal_helpers": project(helpers),
        "without_free_fields": project(free),
    }


def records(raw):
    graphs = json.loads(gzip.decompress(raw), object_pairs_hook=distinct)
    rows = {}
    for name, record in graphs.items():
        if name == "toy":
            require(set(record[1]) == {"q", "x", "u"}, "toy names")
        else:
            require(all(STATE.fullmatch(k) for k in record[1]), "non-state name")
        rows[name] = recount(record)
        normalized = json.dumps(record, separators=(",", ":"), sort_keys=True) + "\n"
        rows[name]["projection"] = sha256(normalized.encode()).hexdigest()
    return {"graph_sha256": sha256(raw).hexdigest(), "rows": rows}


if __name__ == "__main__":
    result = records((V / "v357/graphs.json.gz").read_bytes())
    print(json.dumps(result, indent=2, sort_keys=True))
