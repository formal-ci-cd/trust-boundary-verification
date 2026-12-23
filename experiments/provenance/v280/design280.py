"""One representative of each four-job dependency and operation type up to renaming."""

import sys
from collections import Counter
from itertools import permutations, product
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(V / "v279"), str(V / "v247")]
from design247 import encode, multi, policy, require, sha
from explicit import decode, graph

LETTERS = "abcd"
PAIRS = list(permutations(range(4), 2))
ALL = list(permutations(range(4)))
PERMS = [tuple(PAIRS.index((p[i], p[j])) for i, j in PAIRS) for p in ALL]


def classes():
    legal = set()
    for p in ALL:
        forward = [
            1 << PAIRS.index((p[i], p[j])) for i in range(4) for j in range(i + 1, 4)
        ]
        legal.update(
            sum(v for v, flag in zip(forward, flags, strict=True) if flag)
            for flags in product([False, True], repeat=6)
        )
    require(len(legal) == 543, "all acyclic graphs")
    moved = {
        n: [
            sum(1 << target for i, target in enumerate(order) if n & (1 << i))
            for order in PERMS
        ]
        for n in legal
    }
    remaining = set(product(legal, product(range(1, 5), repeat=4)))
    total = len(remaining)
    result = {}
    for item in sorted(remaining):
        if item not in remaining:
            continue
        mask, modes = item
        orbit = {}
        for e, p in zip(moved[mask], ALL, strict=True):
            labels = [None] * 4
            for i, j in enumerate(p):
                labels[j] = modes[i]
            orbit.setdefault((e, tuple(labels)), p)
        require(min(orbit) == item and orbit.keys() <= remaining, "partition")
        remaining.difference_update(orbit)
        last = max(orbit)
        result[item] = (last, orbit[last], len(orbit))
    require(
        not remaining and sum(x[-1] for x in result.values()) == total == 139008,
        "coverage",
    )
    return result


def render(mask, modes, split):
    y = multi.material(modes[:3])
    last = multi.material((1, 1, modes[3]))["source.yml"].rsplit(b"  c:\n", 1)[1]
    y["source.yml"] += b"  d:\n" + last.replace(b"echo c >", b"echo d >")
    for job, deps in enumerate(decode(mask, 4)):
        if deps:
            marker = f"  {LETTERS[job]}:\n".encode()
            line = (
                "    needs: [" + ", ".join(LETTERS[i] for i in sorted(deps)) + "]\n"
            ).encode()
            require(y["source.yml"].count(marker) == 1, "location")
            y["source.yml"] = y["source.yml"].replace(marker, marker + line)
    import json

    y["settings.json"] = encode(
        {**json.loads(y["settings.json"]), "split_artifact_overwrite": bool(split)}
    )
    return y


def identifier(mask, modes):
    return f"{mask:03x}-" + "".join(map(str, modes))


def policies():
    return [policy(j, d, "card") for j in LETTERS for d in ("report", "review")]


def bits(row):
    return "".join(str(int(v)) for v in row)


def expected(mask, modes, split):
    values, _, _ = graph(modes, decode(mask, 4), split)
    return [bits(t) for _, _, t in values]


def permute(values, rename):
    out = [None] * 8
    for i, j in enumerate(rename):
        out[j * 2 : j * 2 + 2] = values[i * 2 : i * 2 + 2]
    return out


def panel():
    result = {}
    for key, (other, rename, weight) in classes().items():
        name = identifier(*key)
        plans = []
        for split in (False, True):
            predicted = expected(*key, split)
            enum = expected(*other, split)
            require(enum == permute(predicted, rename), "renaming")
            plans.append(predicted)
            for item, answers in [(key, predicted)] + (
                [(other, enum)] if weight > 1 else []
            ):
                case = identifier(*item) + ("-s" if split else "-a")
                require(case not in result, "key")
                y = render(*item, split)
                result[case] = {
                    "args": [*item, split],
                    "sha": {n: sha(f) for n, f in y.items()},
                    "ref": answers,
                    "representative": name,
                    "weight": weight,
                    "control": item != key,
                    "rename": rename,
                }
        require(
            all(
                all(p <= q for p, q in zip(u, v, strict=True))
                for u, v in zip(*plans, strict=True)
            ),
            "split simulates atomic choices",
        )
    return result


if __name__ == "__main__":
    d = panel()
    print("pin", sha(encode(d)), len(d))
    ref = Counter()
    weighted = Counter()
    for r in d.values():
        if r["control"]:
            continue
        split = r["args"][-1]
        tag = "split" if split else "atomic"
        for t in [ref, weighted]:
            weight = 1 if t is ref else r["weight"]
            t[tag + "_models"] += weight
            for v in r["ref"]:
                for label, i in [("save", 0), ("restore", 1), ("fork", 6)]:
                    t[tag + "_" + label] += int(v[i]) * weight
    print(dict(ref), dict(weighted))
