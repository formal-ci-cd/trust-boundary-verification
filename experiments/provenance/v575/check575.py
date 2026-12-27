"""Exhaust all histograms through size five, with unknown forecasts and labels."""

import json
from fractions import Fraction
from itertools import combinations_with_replacement, product
from pathlib import Path

from score575 import AXIS, POLICY, need, score


def table(pairs):
    rows = {k: dict.fromkeys(AXIS, 0) for k in AXIS}
    for i, j in pairs:
        rows[i][j] += 1
    return {"policy": POLICY, "task": "existence", "n": len(pairs), "table": rows}


def brute(pairs):
    values = {
        k: set()
        for k in (
            "precision",
            "recall_decided",
            "yield_all_positives",
            "accuracy_decided",
        )
    }
    for assignment in product(
        *(AXIS[:2] if j == "unknown" else (j,) for _, j in pairs)
    ):
        preds = [i for i, _ in pairs]
        zipped = list(zip(preds, assignment, strict=True))
        tp = zipped.count(("yes", "yes"))
        tn = zipped.count(("no", "no"))
        for k, a, b in (
            ("precision", tp, preds.count("yes")),
            ("recall_decided", tp, tp + zipped.count(("no", "yes"))),
            ("yield_all_positives", tp, assignment.count("yes")),
            ("accuracy_decided", tp + tn, len(pairs) - preds.count("unknown")),
        ):
            values[k].add(Fraction(a, b) if b else None)
    for k, nums in values.items():
        present = nums - {None}
        yield (
            k,
            {
                "lower": str(min(present)) if present else None,
                "upper": str(max(present)) if present else None,
                "zero_possible": None in nums,
            },
        )


def crosscheck():
    v = Path(__file__).resolve().parent.parent
    scored = json.loads((v / "v571/score.json").read_bytes())
    truth = scored["lab_observed_B"]
    pred = scored["lab"]["after_event"]["may"]
    records = json.loads((v / "v574/results.json").read_bytes())
    records["witness_only"] = {
        "excluded": {},
        "recall_range": scored["lab"]["after_event"]["existential"]["recall"]["bounds"],
    }
    for row in records.values():
        pairs = [
            (
                "yes" if pred[t] else "no",
                "yes" if truth[t] else "no" if t in row["excluded"] else "unknown",
            )
            for t in pred
        ]
        result = score(table(pairs))
        r = result["bounds_if_labels_completed"]["recall_decided"]
        need([r["lower"], r["upper"]] == row["recall_range"] and not r["zero_possible"])
    # A cohort with no B evaluation does not constitute observed abstentions.
    example = json.loads((v / "v575/lab.json").read_bytes())
    need(
        example
        == table(
            [
                ("yes" if pred[t] else "no", "yes" if truth[t] else "unknown")
                for t in pred
            ]
        )
    )
    for cohort_arm in scored["lab"].values():
        fixed = cohort_arm["unique"]
        execution = table(
            [
                (
                    "unknown" if fixed[t] is None else "yes" if fixed[t] else "no",
                    "yes" if truth[t] else "no",
                )
                for t in pred
            ]
        )
        execution["task"] = "execution"
        res = score(execution)
        old = cohort_arm["individual"]
        need(
            all(
                res["paired_only"][key] == old[key]
                for key in ("tp", "fp", "tn", "fn", "precision")
            )
        )
        need(
            res["paired_only"]["recall"] == old["recall_decided"]
            and res["paired_only"]["accuracy"] == old["accuracy_decided"]
        )

    cohort = scored["oss"]
    need(cohort["policy_B"]["unscored"] == cohort["pairs"] == 302)
    empty = score(table([("unknown", "unknown")]))
    need(
        empty["paired"] == empty["labeled"] == empty["predicted"] == 0
        and empty["paired_only"]["precision"] is None
    )


if __name__ == "__main__":
    total = 0
    for size in range(1, 6):
        for pairs in combinations_with_replacement(list(product(AXIS, repeat=2)), size):
            need(
                dict(brute(pairs)) == score(table(pairs))["bounds_if_labels_completed"]
            )
            total += 1
    crosscheck()
    for invalid in (
        {"task": "mixed"},
        {"policy": "other"},
        {"n": True},
        {"n": 0},
        {"table": {}},
        {"n": 2},
    ):
        try:
            score(table([("yes", "yes")]) | invalid)
        except ValueError:
            continue
        raise AssertionError("bad table accepted")
    need(total == 2001)
    print("v575: 2001 tables, four lab evidence levels and empty cohort checked")
