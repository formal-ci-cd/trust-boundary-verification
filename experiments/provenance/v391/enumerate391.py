"""Independently enumerate satisfying bit strings and materialize each distinct final valuation."""

import gzip
import json
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent


def require(ok):
    if not ok:
        raise ValueError("explicit audit")


def assignments(table, root, n):
    stack = [(root, 0, 0)]
    while stack:
        node, offset, word = stack.pop()
        if node == -1:
            continue
        if node == -2:
            for tail in range(1 << (n - offset)):
                yield word << (n - offset) | tail
            continue
        pos, low, high = table[node]
        for gap in range(1 << (pos - offset)):
            stem = (word << (pos - offset + 1)) | (gap << 1)
            stack.append((low, pos + 1, stem))
            stack.append((high, pos + 1, stem + 1))


def sets(row):
    order, lookup, values, roots, table = row["graph"]
    require(values == ["FALSE", "TRUE"])
    segments = defaultdict(list)
    for i, name in enumerate(order):
        segments[name.split(".")[0]].append(len(order) - i - 1)
    # Precompute the logical value of contiguous slices; handle interleaved bits separately.
    fields = sorted(row["schema"])

    def decode(name):
        positions = segments[name]
        if not positions:
            require(len(row["schema"][name][1]) == 1)
            return lambda x: 0
        lut = lookup[name]
        lo = min(positions)
        if positions == list(range(max(positions), lo - 1, -1)):
            mask = (1 << len(positions)) - 1
            return lambda x: lut[(x >> lo) & mask]

        def scattered(x):
            index = 0
            for pos in positions:
                index = index * 2 + ((x >> pos) & 1)
            return lut[index]

        return scattered

    functions = [decode(n) for n in fields]
    jobs = [(fields.index(f"pc_j{i}"), j[0]) for i, j in enumerate(row["jobs"])]
    end = {
        i: {
            j
            for j, text in enumerate(row["schema"][fields[i]][1])
            if text in ["skipped", "done", "failed", "cancelled"]
        }
        for i, r in jobs
    }
    out = {}
    for key, root in zip(("initial", "reachable"), roots, strict=True):
        found = set()
        count = 0
        for bits in assignments(table, root, len(order)):
            count += 1
            found.add(bytes(f(bits) for f in functions))
        require(
            count == int(row["summary"][key + "_bitstrings"])
            and len(found) == int(row["summary"][key])
        )
        out[key] = found
    require(out["initial"] <= out["reachable"])
    out["sent"] = {
        v for v in found if all(v[i] in end[i] for i, run in jobs if run == 0)
    }
    out["end"] = {v for v in found if all(v[i] in end[i] for i, run in jobs)}
    return out


def main():
    data = json.loads(gzip.decompress((HERE / "graphs.json.gz").read_bytes()))["rows"]
    comparisons = json.loads((HERE / "results.json").read_bytes())
    require(len(data) == 13 and len(comparisons) == 7)
    cache = {}
    for key, answer in comparisons.items():
        left = "0000004-d-" + key[-5:]
        require(data[left]["schema"] == data[key]["schema"])
        for k in (key, left):
            if k not in cache:
                cache[k] = sets(data[k])
        for phase, a in cache[left].items():
            b = cache[key][phase]
            require(answer[phase] == [len(a - b), len(a & b), len(b - a)])
        print(key, "OK", flush=True)
    require(set(cache) == data.keys())


if __name__ == "__main__":
    main()
