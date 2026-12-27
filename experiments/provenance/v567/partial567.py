"""Independent partial observations on the same corpus. No workflow execution or reachability checks."""

import itertools
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

D = Path(__file__).resolve().parent
V = D.parent
sys.path.insert(0, str(V / "v563"))
from labels563 import digest, encode, label, load_units, need, summary
from match563 import align, read


def disjoint(a, b):
    if a is None or b is None:
        return False
    if a[0] == "exact" and b[0] == "exact":
        return a[1] != b[1]
    if b[0] == "exact":
        return disjoint(b, a)
    _, p, s = a
    _, q, t = b
    if a[0] == "exact":
        return len(p) < len(q) + len(t) or not (p.startswith(q) and p.endswith(t))
    return not (p.startswith(q) or q.startswith(p)) or not (
        s.endswith(t) or t.endswith(s)
    )


def collect(index, sources, previous, w):
    rows = read(previous / "private.json")
    need(
        summary(rows) == read(V / "v563/label-counts.json"),
        "independent definition ledger",
    )
    units = load_units(index)
    partial = [i for i, r in enumerate(rows) if label(r) == "incomplete"]
    payload = [
        [
            [str(sources / "cohort/files" / (h + ".yml")), h, rows[i][side], side]
            for side, h in enumerate(units[i]["inputs"])
        ]
        for i in partial
    ]
    fragments = json.loads(
        subprocess.run(
            ["ruby", D / "fragments567.rb"],
            input=encode(payload),
            capture_output=True,
            check=True,
        ).stdout
    )
    results = {
        "parser": digest((D / "fragments567.rb").read_bytes()),
        "fragments": digest(encode(fragments)),
    }
    for arm in ["fixed", "assumptions"]:
        control = read(w / "trials" / (arm + "-private.json"))
        names = read(w / "names/trials" / (arm + "-private.json"))
        groups = {k: Counter() for k in ["development", "evaluation"]}
        for idx, f in zip(partial, fragments, strict=True):
            a, b = rows[idx]
            count = groups["development" if idx < 100 else "evaluation"]
            common = [
                (x, y) for x, y in itertools.product(a, b) if x[2] and x[2] == y[2]
            ]
            if common:
                count["overlap"] += 1
                for variant, targets, d in [
                    ("main", control, w),
                    ("identity", names, w / "names"),
                ]:
                    success = False
                    for x, y in common:
                        status, _, eq = align(
                            idx,
                            [[x], [y]],
                            units,
                            d / "trials" / f"{arm}-{idx:03d}",
                            targets[idx],
                        )
                        if status == "overlap" and eq is True:
                            success = True
                    count[variant + "_linked"] += int(success)
            elif a and b and all(disjoint(x, y) for x, y in itertools.product(*f)):
                count["separated_by_affixes"] += 1
            else:
                count["undetermined"] += 1
        results[arm] = groups
    return results


def check(data):
    need(data["parser"] == digest((D / "fragments567.rb").read_bytes()), "extraction")
    for key, n, overlap in [("development", 49, 17), ("evaluation", 119, 25)]:
        for arm in ["fixed", "assumptions"]:
            c = data[arm][key]
            need(
                c["overlap"] == overlap
                and c["overlap"] + c["undetermined"] + c.get("separated_by_affixes", 0)
                == n,
                "partition",
            )
            need(
                all(0 <= c[v] <= overlap for v in ("main_linked", "identity_linked")),
                "partial matches",
            )
    # Exhaustively falsify any proposed separation with a short concrete counterexample.
    strings = ["", "x", "y", "xy", "xx"]
    holes = [("hole", p, s) for p, s in itertools.product(strings, repeat=2) if p or s]
    universe = holes + [("exact", s, s) for s in strings[1:]] + [None]

    def instantiate(x):
        if not x:
            return set(strings)
        return {x[1]} if x[0] == "exact" else {x[1] + p + x[2] for p in strings}

    for x, y in itertools.product(universe, repeat=2):
        if disjoint(x, y):
            need(not (instantiate(x) & instantiate(y)), "overlap")


if __name__ == "__main__":
    file = D / "counts.json"
    data = collect(*map(Path, sys.argv[1:])) if len(sys.argv) > 1 else read(file)
    check(data)
    if file.exists():
        need(encode(data) == file.read_bytes(), "counts")
    sys.stdout.buffer.write(encode(data))
