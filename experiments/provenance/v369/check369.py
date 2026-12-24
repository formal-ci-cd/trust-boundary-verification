"""Post-freeze comparison with v365, plus direct traces for n <= 4."""

import json
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import permutations
from pathlib import Path

from states369 import check, encode, strict_masks, summarize

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / "v365"
sys.path.insert(0, str(SOURCE))
from obligations365 import decide

PIN = "654742c9bb27de0d4689436600bc02bc8b9721485d2df1e9374181fea1d6e24a"


def arcs(rows):
    return {
        (i, j) for j, bits in enumerate(rows) for i in range(len(rows)) if bits & 1 << i
    }


def brute(labels, p, edges, hard):
    # Retain complete prefixes instead of memoizing partial assignments.
    ends = defaultdict(set)
    for sequence in permutations(range(len(labels))):
        if any(sequence.index(a) > sequence.index(b) for a, b in edges):
            continue
        seen = set()
        success = True
        for i in sequence:
            if i in hard and labels[i] in seen:
                success = False
            seen.add(labels[i])
        ends[sequence[: sequence.index(p) + 1]].add(success)
    outcome = 0
    for possible in ends.values():
        outcome |= 4 if len(possible) == 2 else 1 if True in possible else 2
    return outcome


def compare():
    check(
        sha256((SOURCE / "obligations365.py").read_bytes()).hexdigest() == PIN,
        "v365 source",
    )
    counted = Counter()
    large = Counter()
    collision_only = Counter()
    failure_reasons = Counter()
    differences = []
    proof = sha256()

    def assess(labels, p, direct, past, expected):
        n = len(labels)
        original, closed = arcs(direct), arcs(past)
        sizes = Counter(labels)
        actual = []
        for mask, answer in zip(strict_masks(n, p), expected, strict=True):
            hard = {i for i in range(n) if mask & 1 << i}
            guess = decide(closed, labels, p, hard)
            actual.append(guess)
            counted["v365"] += 1
            if n >= 6:
                large[answer] += 1
            # Post-hoc sensitivity only. No change to the registered population.
            if all(sizes[labels[i]] > 1 for i in hard):
                collision_only[answer] += 1
            if answer == 2:
                if len({labels[i] for i in hard}) < len(hard):
                    failure_reasons["two_strict_in_group"] += 1
                elif any(j in hard and labels[i] == labels[j] for i, j in closed):
                    failure_reasons["forced_late"] += 1
                else:
                    failure_reasons["collective"] += 1
            if original != closed:
                check(
                    guess == decide(original, labels, p, hard),
                    "transitive edges changed answer",
                )
                counted["nonclosed"] += 1
            if n <= 4:
                check(
                    answer == brute(labels, p, original, hard),
                    "full trace disagrees with memo",
                )
                counted["trace"] += 1
            if guess != answer:
                differences.append([labels, p, direct, past, mask, answer, guess])
        proof.update(encode([labels, p, direct, past]) + bytes(actual))

    saved = json.loads((HERE / "states.json").read_bytes())
    computed = json.loads(encode(summarize(assess)))
    check(saved == computed, "precomparison digest")
    return {
        "counted": counted,
        "n6_to_10": large,
        "post_hoc": {
            "ignore_singleton_tolerance": collision_only,
            "mask_two": failure_reasons,
        },
        "mismatches": differences,
        "formula_rows_sha256": proof.hexdigest(),
        "state_rows_sha256": saved["rows_sha256"],
    }


if __name__ == "__main__":
    result = compare()
    print(json.dumps(result, sort_keys=True, indent=2))
    check(
        not result["mismatches"]
        and result["formula_rows_sha256"] == result["state_rows_sha256"],
        "comparison failed",
    )
