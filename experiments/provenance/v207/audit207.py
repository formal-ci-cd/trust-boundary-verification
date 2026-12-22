"""Recount by erasing a single line of raw YAML, without enumerating parameter edits."""

from collections import Counter, defaultdict
from itertools import combinations

from score207 import P, canonical, decode, expand, merge, plan, read, require


def contrasts():
    ref = plan()
    rows = decode(ref, (P / "answers.tsv").read_text())
    table = {k[:-5]: r["answers"] for k, r in rows.items() if k.endswith("-free")}
    contents = {k: expand(*ref[k + "-free"]["args"]) for k in table}
    alerts, missing = merge(read((P / "signatures.json").read_bytes()), contents)
    require(not missing, "missing alerts")
    index = defaultdict(set)
    for k, v in contents.items():
        lines = tuple(
            v["source.yml"].splitlines() + [b"---"] + v["reader.yml"].splitlines()
        )
        for i in range(len(lines)):
            index[lines[:i] + (None,) + lines[i + 1 :]].add(k)
    edges = set()
    for family in index.values():
        edges.update(combinations(sorted(family), 2))
    unique = Counter()
    found = []
    for left, right in sorted(edges):
        a, b = table[left], table[right]
        changes = {q for q in a if a[q] != b[q]}
        if (
            alerts[left] != alerts[right]
            or not changes
            or any(not x.startswith("pair") for x in changes)
        ):
            continue
        affected = sorted(x[4:] for x in changes)
        require(
            all(a["at" + v] and a["left" + v] and a["right" + v] for v in affected),
            "premises",
        )
        found.append([left, right, affected])
        unique[canonical(left, right)] += 1
    data = read((P / "results.json").read_bytes())
    require(
        len(edges) == sum(a["one_line"] for a in data["metrics"].values()),
        "one-line population",
    )
    require(
        found == data["same_alerts"] and set(unique.values()) == {4},
        "membership and mirror",
    )
    print(len(edges), len(found), len(unique))


if __name__ == "__main__":
    contrasts()
