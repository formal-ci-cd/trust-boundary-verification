"""Score only exact observations. One YAML corresponds to two trust hypotheses."""

import argparse
import sys
from collections import Counter, defaultdict
from pathlib import Path

from design import put, sha

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v6"))
from contrast import inspect
from static_cases import check, files, read

PIN = "7b784d0ca1c9756d52e4fb6c9cafe8418b9c55a6b748240f6c2bb66ac0a7e240"
TOOLS = ("zizmor", "default", "broad")


def score(d):
    plan = d / "plan/design.json"
    check(sha(plan) == PIN, "inputs")
    data = read(plan)
    records = read(d / "trials/all.json")
    check(
        len(records) == 384
        and set(records) == {k + "/" + v for k, c in data.items() for v in c["modes"]},
        "records",
    )
    counts = defaultdict(Counter)
    fractions = defaultdict(Counter)
    outcomes = {}
    diffs = []
    for k, c in data.items():
        obs = {}
        for v, t in c["modes"].items():
            row = records[k + "/" + v]
            check(row == read(d / "trials" / k / v / "record.json"), "ledger")
            for meth in ("sat", "backward"):
                answers = row["results"][meth]["answers"]
                check(
                    answers.keys() == t["expected"].keys() and len(answers) == 15,
                    "windows",
                )
                for query, value in answers.items():
                    if value != t["expected"][query]:
                        diffs.append((k, v, meth, query, value, t["expected"][query]))
                    fractions[meth][value] += 1
            x, y = (row["results"][b]["answers"] for b in ["sat", "backward"])
            if x != y or "unknown" in x.values():
                continue
            obs[v] = {prop for prop, val in x.items() if val == "reach"}
            counts[v].update(obs[v])
        if len(obs) < 4:
            outcomes[k] = "unresolved"
            continue
        labels = []
        for rule in ["all", "per-output"]:
            free, off = obs[rule + "-free"], obs[rule + "-off"]
            check(off <= free, "restriction")
            labels.append(
                "no_completion"
                if "done" not in free
                else "explicit_without_opaque"
                if "direct_done" in off
                else "explicit_depends_on_opaque"
                if "direct_done" in free
                else "opaque_candidate"
                if "opaque_done" in free
                else "no_l2_at_completion"
            )
        check(len(set(labels)) == 1, "method-sensitive labels")
        outcomes[k] = labels[0]
    return {
        "answers": fractions,
        "observations": counts,
        "diffs": diffs,
        "outcomes": Counter(outcomes.values()),
    }, outcomes


def warnings(d):
    src = d / "static"
    check(
        sha(src / "index.json")
        == "ceba2928ae6f47e1823c014d6eae3aa6f8c873dcd6cc7a3a0c27ab5779e2ecbd",
        "static index",
    )
    mapping = read(src / "index.json")
    z = read(src / "zizmor.json")["runs"]
    paths = {p.name: p for p in (src / "inputs").glob("*/*")}
    check(
        len(z) == len(paths) == 48
        and set(paths) == set(z) == {row["id"] for row in mapping.values()},
        "static sample",
    )
    out = {}
    for key, item in mapping.items():
        token = item["id"]
        paths_here = files(paths[token])
        [p] = paths_here
        check(
            not z[token]["status"]
            and sha(p) == sha(d / "plan" / key / "input.yml") == item["sha"],
            "inputs",
        )
        if token not in out:
            out[token] = {tool: inspect(src, token, paths_here, tool) for tool in TOOLS}
    return mapping, out


def main(a):
    result, labels = score(a.root)
    print(result["answers"], len(result["diffs"]), result["outcomes"])
    if a.model_only:
        # Compare the model evidence even when CodeQL and zizmor are absent.
        frozen = read(Path(__file__).with_name("results.json"))
        for name in ("unique_yaml", "alerts"):
            del frozen[name]
        check(result == frozen, "model-only result differs from frozen summary")
        return
    mapping, static = warnings(a.root)
    check(labels.keys() == mapping.keys(), "missing label")
    result["unique_yaml"] = len(static)
    result["alerts"] = {}
    for tool in TOOLS:
        result["alerts"][tool] = {
            "with_warning": sum(bool(r[tool]) for r in static.values()),
            "rules": Counter(x[0] for r in static.values() for x in r[tool]),
        }
    cross = {}
    for key, answer in labels.items():
        token = mapping[key]["id"]
        cross[key] = {"outcome": answer, "group": token, "signal": static[token]}
    out = a.output
    out.mkdir()
    put(out / "summary.json", result)
    put(out / "labels.json", cross)
    print(result["alerts"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--model-only", action="store_true")
    main(p.parse_args())
