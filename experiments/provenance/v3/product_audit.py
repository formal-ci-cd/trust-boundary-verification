"""Validate paired traces, negative controls and the hash of every observation."""

from pathlib import Path
from collections import Counter
import sys

from cohort_v3 import load, digest, lines
from consistency_audit import validate
from levels import save
from crosscheck import parse
from product import KEYS, ORACLE, cases, compose, request_bytes, solve


def classification(answer):
    if not answer:
        return "unknown"
    if not answer["paired"]:
        return "empty"
    if answer["outside"] or answer["detached"]:
        return "invalid"
    if answer["changed"] == answer["same"]:
        return "nonunique" if answer["changed"] else "invalid"
    return "changed" if answer["changed"] else "same"


def controls(source):
    validate("paired_switch" not in source, "unexpected identifier")
    base = source.replace("FROZENVAR\n", "FROZENVAR\n  paired_switch : boolean;\n", 1)
    a = "TRANS actor = 1 -> paired_switch\n"
    b = "TRANS actor = 1 -> !paired_switch\n"
    for name, condition in [("left", a), ("right", b), ("incompatible", a + b)]:
        yield name, base.replace("MODULE worldA(", condition + "MODULE worldA(", 1)
    yield (
        "optional",
        base.replace("  disparity := ", "  disparity := paired_switch & (", 1).replace(
            ";\n  probe_changed", ");\n  probe_changed", 1
        ),
    )
    yield (
        "no_use",
        base.replace(
            "probe_changed & !(lside.observed_pair_use & rside.observed_pair_use)",
            "probe_changed",
            1,
        ),
    )


def trial(old, root, out, run):
    choices = list(cases(old, root))
    label, left, right, positive = next(x for x in choices if x[0] == "cache-direct-branch-write")
    validate(positive, "different control")
    other = next(x[2] for x in choices if x[0] == "cache-direct-constant-write")
    try:
        compose(left, other, "cache")
    except ValueError as e:
        validate(str(e) == "more than source value changed", "wrong rejection reason")
    else:
        raise ValueError("mixed treatments accepted")
    expected = {
        "left": "changed",
        "right": "changed",
        "incompatible": "empty",
        "optional": "nonunique",
        "no_use": "invalid",
    }
    found = {}
    if run:
        out.mkdir()
    for name, model in controls(compose(left, right, "cache")):
        d = out / name
        if run:
            d.mkdir()
            (d / "model.smv").write_text(model)
            save(d / "row.json", {k: solve(d, k) for k in ["bdd", "sat"]})
        status, answers = check(d, model, load(d / "row.json"))
        validate(status == expected[name], name + " " + status)
        found[name] = status
    return found


def check(d, model, row):
    validate((d / "model.smv").read_text() == model, "model changed")
    answers = {}
    for key in ("bdd", "sat"):
        data = row[key]
        validate((d / (key + ".request")).read_bytes() == request_bytes(key), "query drift")
        path = d / (key + ".log")
        validate(digest(path) == data["log"], "log drift")
        if data["code"] != 0 or "answers" not in data:
            continue
        answer = parse(path.read_text(), KEYS)
        validate(answer == data["answers"], "changed answer")
        answers[key] = answer
    if len(answers) != 2:
        return "unknown", None
    if answers["bdd"] != answers["sat"]:
        return "disagree", None
    return classification(answers["bdd"]), answers["bdd"]


def summarize(old, root):
    base = root / "product"
    results = lines(base / "progress.jsonl")
    validate(len(results) == len({r["name"] for r in results}) == 96, "wrong denominator")
    outcome = Counter()
    by_group = {}
    total = Counter()
    agree = 0
    for record, item in zip(results, cases(old, root), strict=True):
        label, left, right, prior = item
        medium = label.split("-")[0]
        d = base / label
        validate(
            record == load(d / "row.json")
            and record["name"] == label
            and record["expected"] == prior,
            "row changed",
        )
        validate(digest(d / "model.smv") == record["model"], "model hash changed")
        status, answers = check(d, compose(left, right, medium), record)
        outcome[status] += 1
        if answers:
            total.update(answers)
        if status == ("changed" if prior else "same"):
            agree += 1
        context = medium + "_" + label.split("-")[-1]
        by_group.setdefault(context, Counter())[status] += 1
    return dict(
        oracle=ORACLE,
        inputs=len(results) * 2,
        pairs=len(results),
        status=dict(outcome),
        by_group=by_group,
        agreed_with_files=agree,
        positive=dict(total),
        controls=trial(old, root, root / "product-controls", False),
    )


if __name__ == "__main__":
    old, root = map(Path, sys.argv[1:3])
    if sys.argv[3:] == ["controls"]:
        print(trial(old, root, root / "product-controls", True))
    else:
        summary = summarize(old, root)
        if len(sys.argv) > 3:
            save(Path(sys.argv[3]), summary)
        else:
            validate(
                summary == load(Path(__file__).with_name("product-results.json")), "changed summary"
            )
        print(summary)
