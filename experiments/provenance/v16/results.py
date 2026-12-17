"""Join by mode, input, goal and model. No vote counts across solver retries."""

import argparse
from collections import Counter
from pathlib import Path

from checker16 import decode
from paired import get, index, pair
from scan import digest, require, write


def solver(path):
    row = get(path / "row.json")
    require(
        row["model"] == digest(path / "q.smv")
        and row["log"] == digest(path / "result.log"),
        str(path),
    )
    answers = decode(
        (path / "result.log").read_text(errors="replace"),
        list(row["answers"]),
        row["status"],
    )
    require(answers == row["answers"], "answer mismatch " + str(path))
    return answers


def records(root):
    rows = get(root / "all.json")
    data = {(r["mode"], r["key"]): r for r in rows}
    require(data and len(data) == len(rows), "missing or repeated: " + str(root))
    return data


def merge(run, out, label, source, data, method):
    for identity, row in data.items():
        mode, key = identity
        require(identity in out, "unexpected input")
        path = run / label
        if method == "direct-layout":
            if row["verdict"] not in ("unexpressed", "rejected"):
                result = solver(path / mode / key)["member"]
                require(row["verdict"] == result, "direct")
            else:
                require(out[identity]["result"] == row["verdict"], "layout exclusion")
                continue
        elif method == "trace":
            path = path / mode / key
            require(get(path / "row.json") == row, key)
            for n, trial in enumerate(row["trials"]):
                t = path / str(n)
                require(digest(t / "run.log") == trial["trace"], key)
            if row["verdict"] == "reach":
                proof = t / "verify"
                require(
                    trial["exit"] == 0
                    and trial["verify"] == "replayed"
                    and digest(proof / "proof.xml") == trial["proof"]
                    and digest(proof / "model.smv") == row["model"]
                    and digest(proof / "run.log") == trial["log"],
                    "replay " + key,
                )
                text = (proof / "run.log").read_text()
                require(
                    "completed successfully" in text
                    and text.count(" ... ok") == row["steps"] > 0,
                    key,
                )
            else:
                require(row["verdict"] == "unknown", "no negative from schedules")
        elif method == "backward":
            path = path / (mode + "-" + key)
            require(
                row["query"] == digest(path / "q.smv")
                and row["log"] == digest(path / "result.log"),
                key,
            )
            verdict = decode(
                (path / "result.log").read_text(errors="replace"),
                ["initial", "member"],
                row["status"],
            )["member"]
            require(row["verdict"] == verdict, key)
        elif method == "barrier":
            require(
                solver(path)["barrier"] == row["verdict"] == "unreachable",
                "blocked join",
            )
        else:
            path = path / (mode + "-" + key)
            answers = solver(path)
            verdict = (
                "unreachable"
                if "unreachable" in answers.values()
                else (
                    answers["received"] if "received" in answers else answers["member"]
                )
            )
            require(verdict == row["verdict"], key)
        require(row["model"] == digest(source / mode / key / "model.smv"), label + key)
        prior = out[identity]
        v = row["verdict"]
        require(v in ("reach", "unreachable", "unknown"), key)
        if v != "unknown":
            require(prior["result"] in ("unknown", v), "conflict " + label + key)
            prior["result"] = v
        prior["evidence"][label] = v


def joint(root, kind, base, keys, modes, parts):
    out = {(m, k): {"result": "unknown", "evidence": {}} for m in modes for k in keys}
    if kind == "typed":
        rows = records(base)
        require(out.keys() == rows.keys(), "typed denominator")
        for identity, row in rows.items():
            if row["verdict"] in ("rejected", "unexpressed"):
                out[identity]["result"] = row["verdict"]
                continue
            check = base / row["mode"] / row["key"]
            require(
                solver(check)["inconsistent"] == row["verdict"] == "unreachable",
                "typed consistency",
            )
            require(digest(check / "model.smv") == row["model"], row["key"])
    for name, method in parts:
        part = records(root / name)
        if name == parts[0][0]:
            require(out.keys() == part.keys(), name + " denominator")
        merge(root, out, name, base, part, method)
    cells = [dict(mode=m, key=k, **r) for (m, k), r in sorted(out.items())]
    transitions = Counter(" / ".join(out[m, k]["result"] for m in modes) for k in keys)
    return {"order": modes, "pairs": transitions, "rows": cells}


def small(root):
    expected = get(root / "reference" / "expected.json")
    rows = get(root / "mini" / "answers.json")
    require(
        len(rows) == len({r["key"] for r in rows}) == len(expected) == 64, "small count"
    )
    results = get(root / "mini" / "results.json")
    require(
        results["expectations"] == digest(root / "reference" / "expected.json"),
        "oracle",
    )
    matched = Counter()
    for r in rows:
        name = r["key"]
        d = root / "mini" / name
        for method in ["bdd", "sat"]:
            require(digest(d / "model.smv") == r["model"], name)
            require(solver(d / method) == r[method] == expected[name]["expected"], name)
        matched.update(r["bdd"].values())
    require(sum(matched.values()) == 576, "cell count")
    data = {r["key"]: r["bdd"] for r in rows}
    differences = {
        q: Counter(
            v[q] + " / " + data[k[:-1] + "1"][q]
            for k, v in data.items()
            if k.endswith("0")
        )
        for q in rows[0]["bdd"]
    }
    return {
        "cells_per_method": matched,
        "watch_to_strict": differences,
        "both_orders": sum(
            r["bdd"]["early"] == r["bdd"]["received"] == "reach" for r in rows
        ),
        "methods": ["bdd", "sat"],
        "pin": results["expectations"],
    }


def aggregate(root):
    paired = pair(root)
    src = index(root / "strict")
    candidates = [k for k, r in src.items() if r.get("media")]
    names = [k for k, r in src.items() if r.get("named")]
    types = get(root / "direct-layout" / "design.json")["cases"]
    declared = sorted({r[0] for r in types})
    require(
        len(candidates) == 92
        and len(names) == 6
        and len(declared) == 30
        and set(declared) <= set(candidates) - set(names),
        "cohorts",
    )
    groups = ["watch", "strict"]
    objects = [
        ("objects", "trace"),
        ("direct", "trace"),
        ("back-object", "solver"),
        ("proof-object", "solver"),
        ("join", "barrier"),
    ]
    members = [("members", "trace"), ("proof-member", "solver")]
    typed = [
        ("direct-layout", "direct-layout"),
        ("replay", "trace"),
        ("inductive", "solver"),
        ("backward", "backward"),
    ]
    for name, checks in [
        ("more-objects", objects),
        ("long-replay", objects),
        ("more-members", members),
    ]:
        if (root / name / "all.json").exists():
            checks.append((name, "trace"))
    for (m, k), r in records(root / "negative").items():
        require(
            solver(root / "negative" / m / k)["inconsistent"]
            == r["verdict"]
            == "reach",
            "mutation undetected",
        )
    return {
        "pairing": paired,
        "small": small(root),
        "objects": joint(root, "object", root, candidates, groups, objects),
        "members": joint(root, "member", root, names, groups, members),
        "typed": joint(
            root, "typed", root / "equiv", declared, ["layout", "both"], typed
        ),
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    result = aggregate(args.root)
    for label in ["objects", "members", "typed"]:
        print(label, result[label]["pairs"])
    write(args.output, result)
