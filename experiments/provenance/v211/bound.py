"""Quantify indistinguishability under three explicitly defined observations."""

import sys
from collections import Counter, defaultdict
from pathlib import Path

from contrast import compare
from test211 import generate, plan, read, require, save

P = Path(__file__).parent


def projection(key, r, obs):
    # Include scenario, receiver and the complete surviving target-only producer.
    base = tuple(sorted(generate(*r["args"], strip=True).items()))
    if key == "only_target":
        return base
    if key == "hide_auxiliary_names":
        blob = generate(*r["args"])["source.yml"]
        return base, blob.replace(b"name: report-b", b"name: report-a")
    if key == "plus_conclusions":
        return base, obs["passes"], obs["fails"]
    raise ValueError(key)


def lower_bound(rows):
    compare(rows)
    out = {}
    for kind in ("only_target", "hide_auxiliary_names", "plus_conclusions"):
        groups = defaultdict(list)
        for k, r in plan().items():
            obs = rows[k]["free"]["answers"]
            groups[projection(kind, r, obs)].append(obs)
        size = Counter(len(v) for v in groups.values())
        summary = {
            "classes": len(groups),
            "sizes": {str(k): v for k, v in size.items()},
        }
        for target in ("received", "write", "mixed"):
            errors = 0
            conflicts = 0
            for observations in groups.values():
                pos = sum(int(r[target]) for r in observations)
                neg = len(observations) - pos
                errors += min(pos, neg)
                conflicts += bool(pos and neg)
            summary[target] = {"at_least": errors, "conflicting_classes": conflicts}
        out[kind] = summary
    return out


if __name__ == "__main__":
    data = lower_bound(read((P / "observations.json").read_bytes()))
    if "--record" in sys.argv:
        save(P / "bound.json", data)
    require(data == read((P / "bound.json").read_bytes()), "lower bound")
    print(data)
