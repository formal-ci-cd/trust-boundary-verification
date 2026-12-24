"""Join the already committed anonymous predictions to v340 and v343 only here."""

import json
import re
import sys
from collections import Counter, defaultdict
from itertools import combinations

from pack363 import HERE, encode, need, pairs, sha

sys.path.insert(0, str(HERE.parent / "v356"))
from design356 import EXAMPLES, NAMES, contrasts, design, read, workflows

PREDICTIONS = "08898b7623a5b54e93a80f4f098327003dc92b419a034bf40646e5fe4113c18c"
STAGES = ("connected", "terminal", "cut", "explicit")


def load():
    raw = (HERE / "predictions.json").read_bytes()
    need(sha(raw) == PREDICTIONS, "frozen prediction")
    table = read(raw)
    corpus = {sha(encode(pair)): pair for pair in pairs()}
    need(len(table) == 64 and corpus.keys() == table.keys(), "predicted inputs")
    rows, ids = design()
    panel = {}
    yml = {}
    for k in rows:
        f = workflows(k)
        pair = tuple(f[n].decode() for n in NAMES)
        tag = sha(encode(pair))
        need(corpus.pop(tag) == pair, k)
        yml[k] = pair
        rec = table[tag]
        need(rec.keys() == set(STAGES) | {"orders", "prefixes"}, k)
        for stage in STAGES:
            data = rec[stage]
            need(all(type(data[x]) is bool for x in ("main", "branch")), k)
            if stage in ("cut", "explicit"):
                need(
                    data["entry"] in ("none", "mixed", "all")
                    and data["branch"] == (data["entry"] != "none"),
                    k,
                )
        need(rec["orders"] == 4 and rec["prefixes"] == 2, k)
        panel[k] = rec
    need(not corpus, "all linked")
    # Identify one-line pairs from actual bytes rather than trusting ID distance.
    groups = {"one_line": [], "sender": [], "rights": [], "v343": []}
    for i, j in combinations(sorted(panel), 2):
        diff = [
            (file, line)
            for file, (l, r) in enumerate(zip(yml[i], yml[j], strict=True))
            for line, (x, y) in enumerate(
                zip(
                    l.splitlines(keepends=True),
                    r.splitlines(keepends=True),
                    strict=True,
                ),
                1,
            )
            if x != y
        ]
        if len(diff) != 1:
            continue
        groups["one_line"].append((i, j))
        file, line = diff[0]
        groups[("sender", "rights")[file]].append((i, j))
        if (i, j) in ids:
            need(file == 0 and line == ids[i, j], (i, j))
            groups["v343"].append((i, j))
    reference = list(contrasts(rows, ids))
    for label, n in zip(groups, (192, 128, 64, 16), strict=True):
        need(
            len(groups[label]) == n
            and groups[label] == [(i, j) for g, i, j in reference if g == label],
            label,
        )
    return rows, panel, groups


def compare_edges(truth, guess, pairs):
    tally = Counter()
    for i, j in pairs:
        old, new = truth[i], truth[j]
        x, y = guess[i], guess[j]
        tally["both_endpoints_equal"] += (old, new) == (x, y)
        if old != new:
            if x == y:
                tally["missed_change"] += 1
            elif (old, new) == (x, y):
                tally["same_direction"] += 1
            else:
                tally["different_direction"] += 1
        elif x != y:
            tally["extra_change"] += 1
        else:
            tally["both_stable"] += 1
    keys = (
        "same_direction",
        "different_direction",
        "missed_change",
        "extra_change",
        "both_stable",
    )
    need(sum(tally[t] for t in keys) == len(pairs), "edge partition")
    return {t: tally[t] for t in (*keys, "both_endpoints_equal")}


def information_bound(rows):
    """Post-hoc: unavoidable errors of *total* classifiers given only these summaries."""
    fixed = set()
    coarse = defaultdict(list)
    outcomes = defaultdict(list)
    for k, row in rows.items():
        files = workflows(k)
        masked, n = re.subn(
            rb"(?m)^( +continue-on-error: )(?:true|false)$",
            rb"\1?",
            files["source.yml"],
        )
        need(n == 5, k)
        fixed.add(masked)
        reader = files["reader.yml"]
        coarse[reader].append(row)
        outcomes[(reader, row["success"], row["failure"])].append(row)
    need(
        len(fixed) == 1 and len(coarse) == 4 and len(outcomes) == 12,
        "summary partition",
    )

    def bound(groups):
        result = {"classes": len(groups)}
        for q in ("main", "branch", "entry"):
            hist = [Counter(x[q] for x in values) for values in groups.values()]
            result[q] = sum(sum(count.values()) - max(count.values()) for count in hist)
        return result

    return {
        "without_tolerance": bound(coarse),
        "plus_reachable_conclusions": bound(outcomes),
    }


def score():
    rows, panel, groups = load()
    result = {
        "predictions": PREDICTIONS,
        "settings": len(rows),
        "orders": sum(r["orders"] for r in panel.values()),
        "prefixes": sum(r["prefixes"] for r in panel.values()),
        "pairs": {g: len(ls) for g, ls in groups.items()},
        "questions": {},
        "examples": {k: panel[k] for k in EXAMPLES},
        "posthoc_minimum_disagreements": information_bound(rows),
    }
    for name in ("main", "branch", "entry"):
        truth = {k: r[name] for k, r in rows.items()}
        obj = {
            "observed": dict(Counter(truth.values())),
            "changes": {
                g: sum(truth[i] != truth[j] for i, j in ls) for g, ls in groups.items()
            },
            "methods": {},
        }
        for stage in STAGES:
            if name == "entry" and stage not in ("cut", "explicit"):
                continue
            guess = {
                k: (row[stage][name] if name == "entry" else int(row[stage][name]))
                for k, row in panel.items()
            }
            wrong = [k for k in sorted(rows) if truth[k] != guess[k]]
            method = {
                "predicted": dict(Counter(guess.values())),
                "different": wrong,
                "pair_results": {
                    g: compare_edges(truth, guess, ls) for g, ls in groups.items()
                },
            }
            if name != "entry":
                method["extra"] = sum(guess[k] for k in wrong)
                method["missed"] = len(wrong) - method["extra"]
            obj["methods"][stage] = method
        result["questions"][name] = obj
    return result


if __name__ == "__main__":
    print(json.dumps(score(), sort_keys=True, indent=2))
