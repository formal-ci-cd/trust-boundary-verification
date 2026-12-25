"""Compare the predicted 48 observable predicates to existing single-orbit measurements."""

import json
import sys
from collections import Counter
from functools import cache
from pathlib import Path

from compare397 import (
    GROUP,
    MODES,
    P,
    covers,
    evaluate,
    need,
    pairs,
    parse,
    prediction,
    summary,
    tag,
    tolerance,
    transform,
)

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v386"))
from audit386 import ALL, JOB_LABELS, SOURCES, load, read

ENTRY = "no_boundary_outcome_saved_entry_branch"
BRANCH = "no_boundary_outcome_saved_branch"
SPLIT = (1 << ALL.index(ENTRY)) | (1 << ALL.index(BRANCH))


@cache
def single(key):
    c, t, mode = parse(key)
    k, u, p = min((transform(c, p), tolerance(t, p), p) for p in GROUP)
    return tag(k, u, mode), p


def restore_labels(bits, p):
    # p maps a vertex of the current graph to the prior single-case representative.
    q = dict(zip(ALL, [x == "1" for x in bits], strict=True))
    mapped = dict(q)
    for name in JOB_LABELS:
        i = int(name[1])
        mapped[name] = q[f"j{p[i]}" + name[2:]]
    return mapped


def projected(key):
    finals, mask = evaluate(key)
    success = any(target == "R" for _, _, target in finals)
    failure = any(target == "W" for _, _, target in finals)
    absent = any(target == "-" for _, _, target in finals)
    check = success or failure
    # With P a sink we can place P last, fixing each possible destination.
    need(bool(mask & 1) == success and bool(mask & 2) == failure, key)
    q = {
        "no_pr_object_available": check,
        "no_pr_object_restored": check,
        "no_pr_artifact_boundary": failure,
        "to_failure": failure,
        "to_success": success,
        "joint": False,
        "terminal_without_receipt": absent,
    }
    for phase in ("saved", "sent"):
        split = phase == "saved" and bool(mask & 4)
        flags = {
            "": check,
            "_yes": failure,
            "_no": success,
            "_branch": split,
            "_only_yes": failure,
            "_only_no": success,
            "_stuck": False,
            "_entry_only_yes": failure,
            "_entry_only_no": success,
            "_entry_stuck": False,
            "_entry_branch": split,
            "_may_block": False,
            "_may_diverge": check,
        }
        q.update({"no_boundary_outcome_" + phase + s: v for s, v in flags.items()})
    for i in range(5):
        for name, s in (("done", "S"), ("failed", "F"), ("skipped", "K")):
            q[f"j{i}_{name}"] = any(jobs[i] == s for jobs, _, _ in finals)
    need(q.keys() == set(ALL), key)
    return q


def observed():
    table = load("direct")
    raw_keys = {k for xy in pairs(None, False) for k in xy}
    mapped = {}
    used = set()
    mismatches = []
    count = 0
    for key in sorted(raw_keys):
        old, p = single(key)
        used.add(old)
        got = restore_labels(table[old][0], p)
        expected = projected(key)
        for name in ALL:
            if got[name] != expected[name]:
                count += 1
                if len(mismatches) < 10:
                    mismatches.append((key, old, name))
        mapped[key] = sum(1 << i for i, n in enumerate(ALL) if got[n])
    need(
        used == {k for k in table if k[-5:] in MODES and int(k[:7], 16) < 1 << 20},
        "single coverage",
    )
    return mapped, {
        "labelled_inputs": len(mapped),
        "distinct_measured_keys": len(used),
        "measured_cells": 48 * len(used),
        "relabelled_cells": 48 * len(mapped),
        "mismatched_cells": count,
        "first_mismatches": mismatches,
    }


def distinguished(key, x):
    # Post hoc joint witness in the finite prediction, absent from the 48.
    return any(jobs[P] == "S" and jobs[x] != "S" for jobs, _, _ in evaluate(key)[0])


def score():
    need(
        json.loads(json.dumps(summary()))
        == read((HERE / "predictions.json").read_bytes()),
        "frozen predictor",
    )
    mapped, coverage = observed()
    out = {
        "measurements_sha256": SOURCES["direct"][1],
        "single_measurements": coverage,
        "groups": {},
    }
    for label, quotient in (("labelled", False), ("quotient", True)):
        out["groups"][label] = {}
        for mode in MODES:
            counts = Counter()
            by_old_needs = {k: Counter() for k in range(P)}
            examples = {}
            for left, right in pairs(mode, quotient):
                equal, before, after = prediction(left, right)
                prior = covers(parse(left)[0], P)
                (extra,) = covers(parse(right)[0], P) - prior
                distinguishes = distinguished(left, extra) and not distinguished(
                    right, extra
                )
                need(distinguishes == (not equal), ("distinguish", left, right))
                a, b = mapped[left], mapped[right]
                delta = a ^ b
                loss = (a & SPLIT) == SPLIT and not b & SPLIT
                cross = (
                    bool(a & (1 << ALL.index(ENTRY))),
                    bool(b & (1 << ALL.index(ENTRY))),
                )
                verbatim = all(single(k)[0] == k for k in (left, right))
                facts = {
                    "pairs": True,
                    "both_keys_already_single_representatives": verbatim,
                    "joint_same_and_two_only_verbatim": equal
                    and delta == SPLIT
                    and verbatim,
                    "split_lost": loss,
                    "split_gained": (b & SPLIT) == SPLIT and not a & SPLIT,
                    "two_only": delta == SPLIT,
                    "unchanged48": delta == 0,
                    "unchanged46": not delta & ~SPLIT,
                    "joint_same_and_two_only": equal and delta == SPLIT,
                    "joint_same_and_other_field_changed": equal
                    and bool(delta & ~SPLIT),
                    "joint_changed_and_two_only": not equal and delta == SPLIT,
                    "joint_changed_and_unchanged48": not equal and delta == 0,
                    "branch_mismatches": cross != (before, after),
                    "joint_witness_lost": distinguishes,
                }
                counts.update({k: int(v) for k, v in facts.items()})
                by_old_needs[len(prior)].update(
                    {
                        "pairs": 1,
                        "equal": int(equal),
                        "equal_and_branch_before": int(equal and before),
                        "equal_and_lost": int(equal and loss),
                        "changed_and_lost": int(not equal and loss),
                    }
                )
                if equal and loss:
                    examples.setdefault(
                        "equal_and_lost_" + str(len(prior)), [left, right]
                    )
                for k in (
                    "joint_changed_and_two_only",
                    "joint_changed_and_unchanged48",
                ):
                    if facts[k]:
                        examples.setdefault(k, [left, right])
            out["groups"][label][mode] = {
                "counts": dict(counts),
                "examples": examples,
                "by_old_needs": by_old_needs,
            }
    return out


if __name__ == "__main__":
    print(json.dumps(score(), sort_keys=True, indent=2))
