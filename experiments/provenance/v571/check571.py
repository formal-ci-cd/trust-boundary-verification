"""Separate terminal forecasts, existential labels, and structural coverage."""

import re
import sys
from fractions import Fraction
from itertools import product

from replay571 import ARMS, PROBE, QUERIES, TAGS, D, V, digest, encode, need, read_file


def ratio(n, d):
    return str(Fraction(n, d)) if d else None


def confusion(p, y):
    need(
        p.keys() == y.keys()
        and all(type(y[t]) is bool and (p[t] is None or type(p[t]) is bool) for t in p),
        "expected booleans and forecast abstentions",
    )

    def cell(i, j):
        return sum(p[t] is i and y[t] is j for t in p)

    tp, fp, fn, tn = (
        cell(i, j)
        for i, j in ((True, True), (True, False), (False, True), (False, False))
    )
    scored = tp + fp + fn + tn
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "abstain_pos": cell(None, True),
        "abstain_neg": cell(None, False),
        "coverage": ratio(scored, len(p)),
        "precision": ratio(tp, tp + fp),
        "recall_decided": ratio(tp, tp + fn),
        "accuracy_decided": ratio(tp + tn, scored),
        "positive_yield": ratio(tp, sum(y.values())),
    }


def partial(pred, witness):
    # No negative certificate assumed. Enumerate unknown concrete truths only here.
    need(
        len(pred) == 12 and all(type(x) is bool for x in pred.values()), "fixed cohort"
    )
    confusion(pred, witness)
    missing = [t for t in pred if not witness[t]]
    cells = [
        confusion(pred, witness | dict(zip(missing, z, strict=True)))
        for z in product((True, False), repeat=len(missing))
    ]

    def span(k):
        values = [Fraction(c[k]) for c in cells if c[k] is not None]
        return {
            "bounds": [str(min(values)), str(max(values))] if values else None,
            "undefined": len(cells) - len(values),
        }

    return {
        "witnesses": sum(witness.values()),
        "unlabelled": len(missing),
        "assignments": len(cells),
        "precision": span("precision"),
        "recall": span("recall_decided"),
        "accuracy": span("accuracy_decided"),
    }


def terminal(q):
    need(
        set(q) == set(QUERIES) and all(type(x) is bool for x in q.values()),
        "query schema",
    )
    need(
        not q["empty"]
        and not q["no_end"]
        and q["can_end"]
        and q["no_event"] == q["safe"],
        "terminal coverage",
    )
    yes, no = not q["no_event"], not q["no_absence"]
    need(yes or no, "no terminal outcome")
    return yes if yes != no else None


def forecasts(file, reference):
    data = read_file(D / file)
    ref = read_file(V / "v564" / reference)
    need(
        data["compiler"]
        == [
            read_file(V / "v559/model.json")["compiler"],
            read_file(V / "v566/metrics.json")["compiler"],
        ]
        and data["solver"] == ref["solver"]
        and data["probe"] == digest(PROBE),
        "tools",
    )
    need(set(data["rows"]) == set(ARMS), "arms")
    out = {}
    for arm, mode in ARMS.items():
        rows = data["rows"][arm]
        need(set(rows) == set(TAGS), "cohort")
        for t, z in rows.items():
            prior = ref["rows"][mode][t]
            need(
                z["model"] == prior["model"]
                and z["inputs"] == prior["inputs"]
                and re.fullmatch("[0-9a-f]{64}", z["probe"]),
                "frozen input or model",
            )
            need(
                all(
                    z["answers"][k] is prior["answers"][j]
                    for k, j in zip(
                        ("safe", "no_event", "no_absence", "no_end", "empty"),
                        ("original", "b", "no_b", "terminal", "init"),
                        strict=True,
                    )
                ),
                "prior answers",
            )
        out[arm] = {t: r["answers"] for t, r in rows.items()}
    need(data["rows"]["before"] == data["rows"]["after"], "same inputs, same SMV")
    return out


def labels():
    data = read_file(V / "v564/observed.json")
    need(
        data["different_owners"] is True
        and data["different_repositories"] is True
        and data["one_pull_request"] is True
        and data["runs"] == 24
        and set(data["rows"]) == set(TAGS),
        "sample",
    )
    y = {}
    for tag, z in data["rows"].items():
        s, r = z["jobs"]["send"], z["jobs"]["collect"]
        need(
            s["contents"] == "read"
            and (
                r["status"] == "skipped"
                and not z["downloads"]
                or r.get("contents") in ("read", "write")
            ),
            "permissions",
        )
        need(
            all(
                v in z["remaining"] and v.startswith("send@")
                for v in z["downloads"].values()
            ),
            "generation",
        )
        y[tag] = bool(z["downloads"]) and r.get("contents") == "write"
    return y


def oss():
    base = read_file(V / "v565/comparison.json")["fixed"]["role_change"]["evaluation"]
    supplemented = read_file(V / "v565/identity.json")["assumptions"]
    extra = supplemented["evaluation"]
    pairs = supplemented["matched"]["evaluation"]["pairs"]
    need(
        base["count"] == extra["count"] == 302 and sum(pairs.values()) == 183,
        "population",
    )
    # Positive = a common explicit name at corresponding positions. No filled-in negatives.
    need(
        set(pairs)
        == {
            i + "/" + j
            for i in ("overlap", "disjoint")
            for j in (i, "rejected", "unrepresented")
        },
        "name relation",
    )
    yes = pairs["overlap/overlap"]
    no = pairs["disjoint/disjoint"]
    pos = sum(n for k, n in pairs.items() if k.startswith("overlap/"))
    return {
        "pairs": base["count"],
        "fixed_roles": base["after"]["both"],
        "supplemented_roles": extra["after"]["both"],
        "explicit_names": {
            "reference": sum(pairs.values()),
            "positive": pos,
            "matched_positive": yes,
            "matched_negative": no,
            "abstain_positive": pos - yes,
            "abstain_negative": sum(pairs.values()) - pos - no,
            "positive_yield": ratio(yes, pos),
        },
        "policy_B": {
            "independently_scored": 0,
            "unscored": base["count"],
            "precision": None,
            "recall": None,
            "accuracy": None,
        },
    }


def count():
    q = forecasts("hosted.json", "records.json")
    need(q == forecasts("portable.json", "portable.json"), "portable")
    y = labels()
    runs = {}
    for arm, answers in q.items():
        single = {t: terminal(r) for t, r in answers.items()}
        may = {t: not r["safe"] for t, r in answers.items()}
        runs[arm] = {
            "unique": single,
            "may": may,
            "individual": confusion(single, y),
            "existential": partial(may, y),
        }
    return {"lab_observed_B": y, "lab": runs, "oss": oss()}


def controls():
    row = {
        "empty": False,
        "safe": False,
        "no_end": False,
        "no_event": False,
        "no_absence": True,
        "can_end": True,
    }
    for delta in (
        {"empty": True},
        {"safe": True},
        {"no_end": True},
        {"can_end": False},
        {"safe": True, "no_event": True},
        {"safe": 0},
    ):
        try:
            terminal(row | delta)
        except ValueError:
            continue
        raise ValueError("accepted invalid query")
    need(terminal(row | {"no_absence": False}) is None, "two terminals")
    need(confusion({"x": None}, {"x": True})["precision"] is None, "undefined")
    sample = dict.fromkeys(TAGS, False)
    need(
        partial(sample, sample)["recall"] == {"bounds": ["0", "0"], "undefined": 1},
        "empty positive set",
    )
    try:
        confusion(sample, sample | {"base": None})
    except ValueError:
        return
    raise ValueError("accepted missing label as negative")


if __name__ == "__main__":
    controls()
    data = encode(count())
    if sys.argv[1:] == ["--print"]:
        sys.stdout.buffer.write(data)
    else:
        need(len(sys.argv) == 1 and data == (D / "score.json").read_bytes(), "score")
        print("v571: lab forecasts, 64 completions per arm, no real-OSS B labels")
