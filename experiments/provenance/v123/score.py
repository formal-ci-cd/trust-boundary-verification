"""File sets, observation gaps and service errors have disjoint denominators."""

from probe123 import matrix, REFERENCE, PIN, read, require, emit, digest
from collections import defaultdict, Counter
from pathlib import Path
import sys


def reached(part, prefix):
    ans = part["results"]["backward"]["answer"]
    require(
        ans == part["results"]["sat"]["answer"]
        and set(ans.values()) <= {"reach", "unreachable"}
        and ans["initial"] == "reach",
        "verified",
    )
    return sorted(
        {
            p.removeprefix("/workspace/") if p else "<unmapped>"
            for k, p in part["paths"].items()
            if k.startswith(prefix) and ans[k] == "reach"
        }
    )


def score(d, ref, extra=()):
    reference = digest(ref / "selection.json")
    require(
        (digest(ref / "plan.json"), reference, digest(d / "plan.json"))
        in [
            *extra,
            (
                PIN,
                REFERENCE,
                "35b5c2c950a15b17844c1bf2a75b3a2fe86fefee568973c8fca5fb6e7a9efb3a",
            ),
            (
                "b440f7def81e84b197f2d668e6526eead06821220f1c3bf34335baa8d3bc38dc",
                "8ff949f88cce3cd49fb1a0ace31c82c7aafbbba1eaafe28577fdd344469ce0f1",
                "af6fea04bdda4c56e91f1e2a4ab9d9b143151bab18ef9e777a9e89b10d6061f1",
            ),
        ],
        "refs",
    )
    answers = read(d / "grid/rows.json")
    plan = read(d / "plan.json")
    matrix0 = read(ref / "plan.json")
    official = read(ref / "selection.json")
    require(
        plan.keys() == answers.keys() and matrix0.keys() == official.keys(), "cell IDs"
    )
    groups = defaultdict(Counter)
    details = {}
    for key, x in answers.items():
        cell, mode = key.split("-")
        truth = official[cell][mode]
        t = matrix0[cell]
        gen = x["general"]
        pair = x["pair"]
        issues = []
        record = dict(source=t["shape"], pattern=t["pattern"], kind=mode)
        for group in ("all", mode):
            g = groups[group]
            g["n"] += 1
            g["no_query"] += "rejected" in pair
            g["not_modelled"] += "rejected" in gen
        if "error" in truth:
            issues.append("selector_error")
            record["error"] = truth["error"]
        elif "rejected" in gen:
            issues.append("compile_rejection")
        else:
            files = sorted(truth["files"])
            dst = (
                files
                if mode == "cache"
                else sorted("inbox/" + v for v in truth["members"])
            )
            members = reached(gen, "m")
            restored = reached(gen, "r")
            model_saved = gen["results"]["sat"]["answer"]["object"] == "reach"
            expected_object = bool(truth.get("entries", files))
            record.update(
                files=files,
                model_members=members,
                expected_dst=dst,
                model_receipts=restored,
                diagnostics=gen["codes"],
                object=model_saved,
                expected_object=expected_object,
            )
            if members != files:
                issues.append("save_difference")
            if restored != dst:
                issues.append("receipt_difference")
            if expected_object != model_saved:
                issues.append("object_difference")
            if "rejected" not in pair:
                actual = reached(pair, "p")
                record["observed"] = actual
                require(
                    members == reached(pair, "m") and restored == reached(pair, "r"),
                    "instrumentation",
                )
                if actual != dst:
                    issues.append("placement_difference")
            elif dst:
                issues.append("unexpressed_positive")
            for group in ("all", mode):
                g = groups[group]
                g["comparable"] += 1
                g["nonempty"] += bool(dst)
                g["directory_only"] += expected_object and not files
                g["selected_and_received_equal"] += members == files and restored == dst
                if "rejected" not in pair:
                    g["placements_tested"] += 1
                    g["placement_match"] += actual == dst
                else:
                    g["no_members_expected"] += not dst
        for group in ("all", mode):
            if issues:
                groups[group]["cases_with_issue"] += 1
            groups[group].update(issues)
        if issues:
            details[key] = dict(record, issues=issues)
    emit(d / "issues.json", details)
    emit(
        d / "summary.json",
        dict(
            answers=digest(d / "grid/rows.json"),
            issues=digest(d / "issues.json"),
            official=reference,
            groups=groups,
        ),
    )
    print(groups["all"])
    print(Counter((r["kind"], r["pattern"]) for r in details.values()).most_common(32))


if __name__ == "__main__":
    score(*map(Path, sys.argv[1:]))
