"""Check the published tables using only the repository and Python."""

from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

from compare185 import DIMS, PROPS, need, read, summarize
from design181 import generate, plan


def recount():
    rows = read(Path(__file__).with_name("rows.json").read_bytes())
    result = read(Path(__file__).with_name("results.json").read_bytes())
    design = {k: v for k, v in plan().items() if k.endswith("-free")}
    need(rows.keys() == design.keys(), "cases")
    for name, row in rows.items():
        need(row["dimension"] == design[name]["params"][:-1], name)
        expected = design[name]["expected"].copy()
        expected["separate"] = expected["old"] and expected["new"]
        need(row["answer"] == {p: expected[p] for p in PROPS}, name)
    need(summarize(rows, result["zizmor"]) == result, "tables")

    # Reconstruct the contrasts by grouping on the three held dimensions.
    cells = Counter()
    for idx, label in enumerate(DIMS):
        groups = defaultdict(list)
        for row in rows.values():
            dims = row["dimension"]
            groups[tuple(dims[:idx] + dims[idx + 1 :])].append(row)
        changed = Counter()
        for group in groups.values():
            for a, b in combinations(group, 2):
                changed["pairs"] += 1
                for prop in PROPS:
                    changed[prop] += a["answer"][prop] != b["answer"][prop]
                cells[
                    a["answer"]["p2"] != b["answer"]["p2"], a["calls"] != b["calls"]
                ] += 1
        need(
            all(result["comparisons"][label][k] == v for k, v in changed.items()), label
        )
    need(
        cells
        == {(True, True): 4, (True, False): 20, (False, True): 20, (False, False): 64},
        "P2",
    )
    print(
        f"{len(rows)} cases, {sum(cells.values())} pairs. (P2 changed, alerts changed): {dict(cells)}"
    )

    for x, y, prop, source, line in [
        (28, 34, "p2", "source.yml", 16),
        (24, 25, "write", "reader.yml", 10),
        (24, 26, "branch", "reader.yml", 9),
    ]:
        left, right = f"c{x}-free", f"c{y}-free"
        a, b = rows[left], rows[right]
        need(a["calls"] == b["calls"], left)
        need([p for p in PROPS if a["answer"][p] != b["answer"][p]] == [prop], left)
        before, after = (generate(*design[k]["params"]) for k in (left, right))
        changes = [
            (n, i)
            for n in before
            for i, (old, new) in enumerate(
                zip(before[n].splitlines(), after[n].splitlines(), strict=True), 1
            )
            if old != new
        ]
        need(changes == [(source, line)], left)
        print(
            f"{left} -> {right} ({source} line {line}): {prop} {a['answer'][prop]} -> {b['answer'][prop]}"
        )


if __name__ == "__main__":
    recount()
