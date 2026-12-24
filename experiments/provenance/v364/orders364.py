"""Classify the possible endpoints after each publication prefix of a five-job order."""

import json
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import combinations, permutations
from pathlib import Path

V = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(V / "v340"))
import reference340 as template

N = tuple(range(5))
LABELS = ("preA", "preB", "postA", "postB", "publish")
GROUP = [s + (4,) for s in permutations(range(4)) if s[0] // 2 == s[1] // 2]


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def bit(i, j):
    return 1 << (i * 5 + j)


def covers(c):
    return [
        (i, j)
        for i in N
        for j in N
        if c & bit(i, j) and not any(c & bit(i, k) and c & bit(k, j) for k in N)
    ]


def orders():
    # For each total order, distribute it to exactly the transitive subrelations.
    table = defaultdict(lambda: defaultdict(set))
    for sequence in permutations(N):
        prefix = sequence[: sequence.index(4)]
        late = sum(1 << i for i in N[:4] if sequence.index(i) > sequence.index(i ^ 1))
        edges = list(combinations(sequence, 2))
        trans = [
            (bit(i, j) | bit(j, k), bit(i, k)) for i, j, k in combinations(sequence, 3)
        ]
        choices = [0]
        for e in edges:
            choices.extend([v | bit(*e) for v in choices])
        for mask in choices:
            if all(mask & pair != pair or mask & arc for pair, arc in trans):
                table[mask][prefix].add(late)
    return {
        k: tuple(set(map(tuple, map(sorted, v.values())))) for k, v in table.items()
    }


def classify(groups, t):
    # Whether the late writers are all tolerated is exactly the generation outcome.
    classes = set()
    for group in groups:
        outcomes = {late & t == late for late in group}
        classes.add(4 if len(outcomes) == 2 else 1 if True in outcomes else 2)
    return sum(classes)


def orbit(c, t):
    arcs = [(i, j) for i in N for j in N if c & bit(i, j)]
    return {
        (
            sum(bit(p[i], p[j]) for i, j in arcs),
            sum(1 << p[i] for i in N[:4] if t & (1 << i)),
        )
        for p in GROUP
    }


def catalogue():
    lut = {}
    expanded = orders()
    for c, groups in sorted(expanded.items()):
        for t in range(16):
            lut[(c, t)] = classify(groups, t)
    owners = {}
    for pair, result in lut.items():
        if pair in owners:
            continue
        cousins = orbit(*pair)
        need(
            min(cousins) == pair
            and all(lut[v] == result and v not in owners for v in cousins),
            "symmetry",
        )
        for v in cousins:
            owners[v] = pair
    need(owners.keys() == lut.keys(), "partition")
    return lut, Counter(owners.values()), expanded


def tag(c, t):
    return f"{c:07x}-{t:x}"


def inputs(c, t):
    y = template.inputs((0, 0, 0, 0, 1, 0))
    intro, rest = y["source.yml"].decode().split("jobs:\n", 1)
    out = intro + "jobs:\n"
    deps = covers(c)
    for block in LABELS:
        start = rest.index("  " + block + ":\n")
        end = min(
            [
                pos
                for job in LABELS
                if (pos := rest.find("  " + job + ":\n", start + 1)) >= 0
            ]
            + [len(rest)]
        )
        line = rest[start:end].splitlines(keepends=True)
        i = LABELS.index(block)
        pred = [LABELS[j] for j, k in deps if i == k]
        out += line[0]
        if pred:
            out += "    needs: [" + ", ".join(pred) + "]\n"
        body = "".join(s for s in line[1:] if not s.startswith("    needs: "))
        need(
            body.count("continue-on-error: false") == 1 and "if: always()" in body,
            block,
        )
        if t & (1 << i):
            body = body.replace("continue-on-error: false", "continue-on-error: true")
        out += body
    return {**y, "source.yml": out.encode()}


def expected(score):
    good = bool(score & 5)
    bad = bool(score & 6)
    branch = bool(score & 4)
    result = {
        "no_pr_artifact_boundary": good,
        "no_pr_object_available": True,
        "no_pr_object_restored": True,
        "to_success": good,
        "to_failure": bad,
        "joint": False,
        "terminal_without_receipt": False,
    }
    for name in ("saved", "sent"):
        saved = name == "saved"
        flags = [
            True,
            good,
            bad,
            saved and branch,
            False,
            good,
            bad,
            bool(score & 1) if saved else good,
            bool(score & 2) if saved else bad,
            saved and branch,
            False,
            False,
            True,
        ]
        result.update(
            {
                "no_boundary_outcome_" + name + k: x
                for k, x in zip(template.KEYS, flags, strict=True)
            }
        )
    return result


def record(pair, score, size):
    return {
        "inputs": {k: template.digest(v) for k, v in inputs(*pair).items()},
        "expected": expected(score),
        "type": score,
        "size": size,
    }


def panel():
    lut, sizes, groups = catalogue()
    rows = {tag(*k): record(k, lut[k], n) for k, n in sorted(sizes.items())}
    expand = sha256()
    mismatch = 0
    for (c, t), result in lut.items():
        expand.update(f"{c} {t} {result}\n".encode())
        winners = {late for g in groups[c] for late in g}
        free = all(any(late & m & ~t == 0 for late in winners) for m in (3, 12))
        need(free or not result & 5, "independent necessary condition")
        mismatch += free and not (result & 5)
    trial = bit(0, 2) | bit(3, 1)
    need(lut[trial, 9] == 2 and len(groups[trial]) > 0, "forbidden simultaneous order")
    pilot = set()
    for field in (lambda k: lut[k], lambda k: len(covers(k[0])), lambda k: sizes[k]):
        first = {}
        for pair in sorted(sizes):
            first.setdefault(field(pair), tag(*pair))
        pilot.update(first.values())
    pilot.add(tag(*min(orbit(trial, 9))))
    summary = {
        "orders": len(groups),
        "labelled": len(lut),
        "representatives": len(rows),
        "orbit_sizes": Counter(sizes.values()),
        "expanded": expand.hexdigest(),
        "types": Counter(lut.values()),
        "representative_types": Counter(lut[k] for k in sizes),
        "extra_independent_success": mismatch,
        "pin": template.digest(template.encode(rows)),
        "pilot": sorted(pilot),
    }
    return json.loads(json.dumps(summary)), rows


if __name__ == "__main__":
    summary, _ = panel()
    print(json.dumps(summary, sort_keys=True, indent=2))
