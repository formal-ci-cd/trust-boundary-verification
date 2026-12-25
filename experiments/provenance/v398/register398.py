"""Freeze matched representatives with both endpoints relabelled by the same permutation."""

import sys
from collections import Counter
from pathlib import Path

D = Path(__file__).resolve().parent
sys.path[:0] = [str(D.parent / v) for v in ("v391", "v397")]
from compare397 import pairs, prediction
from ends391 import encode, inputs, need, read, sha


def selected():
    items = {}
    sample = {}
    for left, right in pairs():
        obs = prediction(left, right)
        need(len(obs) == 3 and all(type(v) is bool for v in obs), "prediction")
        key = (left, right)
        need(key not in items, "duplicate")
        items[key] = tuple(map(int, obs))
        sample.setdefault((left[-5:], obs), key)
    need(list(items) == sorted(items), "sorted")
    first = set(sample.values())
    for m in ("AAAAA", "DDDDD"):
        pair = ("0000004-d-" + m, "0000014-d-" + m)
        need(pair in items and items[pair] == (1, 1, 0), "observed example")
        first.add(pair)
    return items, sorted(first)


def panel():
    rows, first = selected()
    keys = sorted({k for pair in rows for k in pair})
    sources = {k: {name: sha(v) for name, v in inputs(k).items()} for k in keys}
    counts = Counter()
    digest = bytearray()
    for (a, b), (same, x, y) in rows.items():
        counts[f"{a[-5:]}-{same}{x}{y}"] += 1
        digest.extend(f"{a} {b} {same} {x} {y}\n".encode())
        need(
            sources[a]["reader.yml"] == sources[b]["reader.yml"]
            and sources[a]["settings.json"] == sources[b]["settings.json"]
            and sources[a]["source.yml"] != sources[b]["source.yml"],
            "pair",
        )
    frozen = {
        "counts": dict(counts),
        "models": len(keys),
        "pairs": len(rows),
        "prediction": sha(digest),
        "files": sha(encode(sources)),
        "pilot": [list(p) for p in first],
    }
    return frozen, rows


def fixed():
    d, r = panel()
    need(d == read((D / "plan.json").read_bytes()), "registration")
    return d, r


if __name__ == "__main__":
    import json

    print(json.dumps(panel()[0], indent=2, sort_keys=True))
