"""Keep first-pass results separate from later time or memory budgets."""

import argparse, sys, json, statistics
from collections import Counter
from pathlib import Path
from scale import require, digest, read, emit, freeze, METHODS
from extend import label


def summary(d, record, plan):
    counters = {}
    for method in METHODS:
        cases = {k: v for k, v in record.items() if k.startswith(method + "/")}
        require(len(cases) == len(plan), "cells")
        actual = Counter()
        reasons = Counter()
        rss = []
        ms = []
        for k, v in cases.items():
            p = d / "main" / k
            answer = v["answer"]
            text = label(p)
            if answer == "unknown":
                require(
                    text
                    not in (
                        "completed-safety-only",
                        "completed-with-unknown-coverage",
                        "completed",
                    ),
                    "reason",
                )
            else:
                require(plan[k.split("/")[1]]["expected"] == answer, "reference")
                ms.append(v["ms"])
            actual[answer] += 1
            reasons[text] += 1
            rss.append(v["rss"])
        counters[method] = dict(
            answers=actual,
            raw_status=reasons,
            peak_bytes=max(rss),
            median_ms_completed=statistics.median(ms),
            max_ms_completed=max(ms),
        )
    return counters


def run(a):
    d = a.root
    pairs = freeze(d)
    plan = read(d / "design.json")
    models = read(d / "models.json")
    base = read(d / "main.json")
    require(
        len(base) == len(METHODS) * len(pairs) and pairs.keys() == models.keys(),
        "base size",
    )
    first = summary(d, base, plan)
    bdd = {k: base["bdd/" + k] for k in plan}
    original = Counter()
    extra = Counter()
    solved = Counter()
    detail = {}
    loss = {}
    for k, row in bdd.items():
        if row["answer"] == "unknown":
            phase = "longest" if plan[k]["n"] == 256 else "longbdd"
            p = d / phase / "bdd" / k
            info = read(p / "record.json")
            raw = read(p / "answer.json")
            require(info["base"] == models[k]["model"], "model")
            require(
                info["check"] == digest(p / "verify.log")
                and info["log"] == digest(p / "answer.json")
                and not info["exit"]
                and not info["timeout"],
                "files",
            )
            require(
                raw["initial_states_nonempty"] is True
                and raw["property"] == "no_run_pair_placement"
                and raw["status"] == "completed-safety-only"
                and raw["mode"] == "bdd"
                and raw["reachability"] in ("reachable", "unreachable"),
                "status",
            )
            ans = "reach" if raw["reachability"] == "reachable" else "unreachable"
            extra[ans] += 1
            elapsed = info["elapsed_ms"]
            detail[k] = dict(
                seconds=round(elapsed / 1000, 3),
                log=info["check"],
                max_rss=info["rss_bytes"],
            )
        else:
            ans = row["answer"]
            original[ans] += 1
            elapsed = row["ms"]
        require(ans == plan[k]["expected"], "prediction")
        solved[ans] += 1
        loss[k] = dict(answer=ans, ms=elapsed)
    out = dict(
        total=len(plan),
        positive=sum(r["expected"] == "reach" for r in plan.values()),
        max_steps=max(r["n"] for r in plan.values()) + 2,
        inputs=digest(d / "design.json"),
        models=digest(d / "models.json"),
        base=digest(d / "main.json"),
        initial=first,
        first_bdd=original,
        additional_bdd=extra,
        bdd=solved,
        details=detail,
        bdd_longest_ms=max(v["ms"] for v in loss.values()),
    )
    emit(d / "initial-summary.json", out)
    print(dict(solved), out["bdd_longest_ms"])
    if a.phase:
        updates = {}
        all_answers = {k: row["answer"] for k, row in base.items()}
        for name in a.phase:
            totals = Counter()
            reasons = Counter()
            prior = read(d / name / "rows.json")
            for key, row in prior.items():
                if row is None:
                    totals["deferred"] += 1
                    continue
                if name.startswith("memory-"):
                    k = "deep/" + key
                else:
                    k = key
                require(
                    k in all_answers and base[k]["answer"] == "unknown",
                    "unexpected retry",
                )
                f = d / name / key
                reason = label(f)
                require(
                    row["log"] == digest(f / "verify.log")
                    and read(f / "record.json")["base"]
                    == models[k.split("/")[1]]["model"],
                    "retry data",
                )
                v = row["answer"]
                if v != "unknown":
                    require(
                        v == plan[k.split("/")[1]]["expected"]
                        and all_answers[k] in (v, "unknown"),
                        "contradiction",
                    )
                    all_answers[k] = v
                totals[k.split("/")[0] + "/" + v] += 1
                reasons[k.split("/")[0] + "/" + reason] += 1
            updates[name] = dict(
                rows=digest(d / name / "rows.json"), results=totals, reasons=reasons
            )
        after = Counter(k.split("/")[0] + "/" + v for k, v in all_answers.items())
        emit(
            d / (a.output + ".json"),
            dict(first=digest(d / "initial-summary.json"), phases=updates, after=after),
        )
        print(after)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("--phase", nargs="+")
    p.add_argument("--output", default="extensions")
    run(p.parse_args())
