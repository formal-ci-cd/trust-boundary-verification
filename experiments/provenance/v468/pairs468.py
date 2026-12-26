"""Predeclared paired indices and observation projections. No predictions required."""

from inputs468 import BASE, DAGS, EDGES, FACTORS, JOBS, PARENTS, TOTAL


def edge_pairs():
    """Yield (sparser mask, denser mask, redundant) for every single-edge addition."""
    for dag in DAGS:
        parents = [set(row) for row in PARENTS[dag]]
        for p in range(4):
            for row in parents:
                if p in row:
                    row.update(parents[p])
        for bit, (x, y) in enumerate(EDGES):
            other = dag | (1 << bit)
            if other != dag and other in BASE:
                yield dag, other, JOBS.index(x) in parents[JOBS.index(y)]


def pairs(kind):
    """Yield 0-based index pairs. Compare raw rows without dropping missing answers."""
    if kind in ("order", "redundant"):
        for first, second, redundant in edge_pairs():
            if redundant == (kind == "redundant"):
                for offset in range(len(FACTORS)):
                    yield BASE[first] + offset, BASE[second] + offset
    elif kind in ("allow", "split", "no_overwrite"):
        # Adjacent blocks in FACTORS alternate allow every 2 rows and split every 8.
        stride = 2 if kind == "allow" else 8
        for i in range(TOTAL):
            if i & stride:
                continue
            no_overwrite = FACTORS[i % len(FACTORS)][0] == "NNNN"
            if kind == "allow" or (kind == "no_overwrite") == no_overwrite:
                yield i, i + stride
    else:
        raise ValueError(kind)


def legacy(bits):
    """Recover the three aggregates and the previous twenty questions per generation."""
    if len(bits) != 75 or set(bits) - {"0", "1"}:
        raise ValueError("incomplete or invalid answers")
    result = list(bits[:3])
    for base in range(3, 75, 18):
        for j in range(2):
            start = base + j * 8
            masks = {m for m, v in enumerate(bits[start:start + 8]) if v == "1"}
            result.append(str(int(bool(masks))))
            for needed in (1, 2, 4, 3, 5, 6, 7):
                result.append(str(int(any(m & needed == needed for m in masks))))
            result.extend([bits[start], bits[base + 16 + j]])
    return "".join(result)
