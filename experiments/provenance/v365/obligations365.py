"""Two reachability relations on jobs. No winner variables or execution paths."""

import json
import sys
from collections import Counter
from hashlib import sha256

from cut365 import strict_orders  # Input generator only.

REFERENCE = "914ffca9b3ee0a4d9cdd36a4b4463f350a3003327919775c307de9f812a98af9"


def closure(nodes, edges):
    """Positive-length paths. A reflexive result identifies a directed cycle."""
    out = {i: set() for i in nodes}
    for u, v in edges:
        out[u].add(v)
    relation = set()
    for node in nodes:
        pending = list(out[node])
        while pending:
            v = pending.pop()
            if (node, v) not in relation:
                relation.add((node, v))
                pending.extend(out[v])
    return relation


def decide(dependencies, names, publish, hard):
    """A single unconditional save per job. Every job must finish."""
    if names.count(names[publish]) != 1:
        raise ValueError("the publication must be unique")
    nodes = range(len(names))
    d = closure(nodes, dependencies)
    if any((i, i) in d for i in nodes):
        raise ValueError("cyclic input")
    # Each job that cannot tolerate losing must precede all its competitors.
    f = {(u, v) for u in hard for v in nodes if u != v and names[u] == names[v]} - d
    h = closure(nodes, d | f)
    if any((i, i) in h for i in nodes):
        return 2
    success_only = all((publish, u) not in h for u, _ in f)
    failure_only = any((publish, v) not in d for _, v in f)
    both = any((u, publish) not in h for u, _ in f)
    return int(success_only) + 2 * failure_only + 4 * both


def run(print_rows):
    stamp = sha256()
    tally = Counter()
    for mask in sorted(strict_orders()):
        deps = {(i, j) for i in range(5) for j in range(5) if mask & (1 << (5 * i + j))}
        for t in range(16):
            hard = {i for i in range(5) if not (t >> i) & 1}
            value = decide(deps, ("A", "A", "B", "B", "report"), 4, hard)
            line = f"{mask} {t} {value}\n".encode("ascii")
            stamp.update(line)
            tally[value] += 1
            if print_rows:
                sys.stdout.buffer.write(line)
    if sum(tally.values()) != 67696 or stamp.hexdigest() != REFERENCE:
        raise ValueError((tally, stamp.hexdigest()))
    if not print_rows:
        print(
            json.dumps(
                {
                    "rows": sum(tally.values()),
                    "sha256": stamp.hexdigest(),
                    "masks": tally,
                },
                sort_keys=True,
                indent=2,
            )
        )


if __name__ == "__main__":
    run(sys.argv[1:] == ["--rows"])
