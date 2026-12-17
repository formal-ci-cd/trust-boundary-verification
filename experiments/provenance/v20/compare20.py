"""Compare the same synthetic YAML. The analyzers do not see the scenario or policy."""

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from prepare import design, digest, require, write

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v6"))
from checker16 import decode
from contrast import inspect

SUITES = ("default", "broad", "zizmor")
INDEX = "800ec680d464c723a8cbd34c8d59bcdda693232684b7391ab582b00809e524bf"


def read(p):
    return json.loads(p.read_bytes())


def collect(src, index):
    z = read(src / "zizmor.json")["runs"]
    refs = {p.name: p for p in (src / "inputs").glob("*/*")}
    require(
        len(refs) == 138 and set(refs) == set(z) == {i["id"] for i in index.values()},
        "incomplete controls",
    )
    signals = {}
    for item in index.values():
        key = item["id"]
        files = sorted((refs[key] / ".github/workflows").glob("*.yml"))
        require({p.name: digest(p) for p in files} == item["yaml"], key)
        require(not z[key]["status"], key)
        if key in signals:
            continue
        signals[key] = {s: inspect(src, key, files, s) for s in SUITES}
    return signals


def verify(pair, d):
    require(
        pair == read(d / "record.json") and pair["model"] == digest(d / "model.smv"),
        "product",
    )
    answers = pair["sat"]
    require(
        answers == pair["bdd"]
        and len(answers) == 13
        and set(answers.values()) <= {"reach", "unreachable"},
        "unknown",
    )
    for mode in ("sat", "bdd"):
        root = d / mode
        r = read(root / "result.json")
        require(
            not r["status"]
            and r["model"] == digest(root / "q.smv")
            and r["commands"] == digest(root / "commands")
            and r["log"] == digest(root / "result.log"),
            "provenance",
        )
        names = re.findall(
            r"^echo BEGIN_(\w+)_V16$", (root / "commands").read_text(), re.MULTILINE
        )
        require(
            decode((root / "result.log").read_text(), names, 0)
            == answers
            == r["answers"],
            "raw answers",
        )
    require(answers["complete"] == answers["initial"] == "reach", "empty pair")
    require(
        answers["detached"]
        == answers["outside"]
        == answers["scope_mismatch"]
        == "unreachable",
        "unsupported",
    )
    require(
        answers["linked"] != answers["unlinked"]
        and answers["same"] != answers["effect"],
        "ambiguous",
    )
    return answers


def label(a):
    if a["effect"] == "reach":
        require(a["linked"] == a["permit"] == "reach", "effect")
        return "changed"
    if a["linked"] == "reach":
        require(a["permit"] == a["linked_same"] == "reach", "linked")
        return "linked_same"
    return "not_linked" if a["permit"] == "reach" else "no_write"


def summarize(rows):
    result = {}
    for medium in ("artifact", "cache", "all"):
        subset = [r for r in rows if medium == "all" or r["medium"] == medium]
        facts = {"pairs": len(subset), "policy": Counter(r["label"] for r in subset)}
        for s in SUITES:
            signatures = defaultdict(set)
            alerts = Counter()
            for r in subset:
                left, right = r["signals"][s]
                require(left == right, "different alert signatures across values")
                signatures[(r["medium"], r["scope"], left, right)].add(r["label"])
                if left:
                    alerts[r["label"]] += 1
            facts[s] = {
                "warning_pairs": sum(alerts.values()),
                "by_policy": alerts,
                "distinct_warning_signatures": len({r["signals"][s] for r in subset}),
                "signatures_with_medium_scope": len(signatures),
                "mixed_labels": sum(len(v) > 1 for v in signatures.values()),
                "range_of_alert_counts": sorted(
                    {len(r["signals"][s][0]) for r in subset}
                ),
            }
        facts["changed_call"] = sum(r["answers"]["call"] == "reach" for r in subset)
        facts["changed_argument"] = sum(
            r["answers"]["argument"] == "reach" for r in subset
        )
        result[medium] = facts
    return result


def main(a):
    src = a.root / "static"
    require(digest(src / "index.json") == INDEX, "source freeze")
    index, sources = design(a.original)
    require(index == read(src / "index.json"), "material changes")
    pair = {p["key"]: p for p in read(a.root / "policy/records.json")}
    require(
        len(pair) == len(read(a.root / "policy/records.json")) == 96, "number of pairs"
    )
    signals = collect(src, index)
    ids = defaultdict(dict)
    for name, item in index.items():
        k, side = item["pair"], item["side"]
        wd = a.root / "policy" / k / side
        require(
            {p.name: digest(p) for p in wd.glob("*.yml")} == item["yaml"]
            and digest(wd / "scenario.json") == item["scenario"],
            name,
        )
        require(read(wd / "model.smv.map.json")["lineage"]["require_untrusted"], name)
        ids[k][side] = (item["id"], item["scenario"])
    distinct = {}
    all_rows = []
    duplicates = {}
    for name, r in sorted(pair.items()):
        inputs = tuple(ids[name][s] for s in "ab")
        a0 = verify(r, a.root / "policy" / name)
        facts = {
            "medium": name.split("-")[0],
            "scope": name.rsplit("-", 1)[1],
            "label": label(a0),
            "signals": {s: tuple(signals[k][s] for k, _ in inputs) for s in SUITES},
            "answers": a0,
        }
        all_rows.append(facts)
        if inputs in distinct:
            key, previous = distinct[inputs]
            require(previous == facts, "duplicate disagreement")
            duplicates[name] = key
        else:
            distinct[inputs] = (name, facts)
    unique = [r for _, r in distinct.values()]
    require(len(unique) == 92, "dedup")
    stats = {
        "full": summarize(all_rows),
        "unique": summarize(unique),
        "duplicates": duplicates,
        "yaml_bundles": len(sources),
        "yaml_files": sum(len(index[k]["yaml"]) for k, _ in sources.values()),
        "unique_conditions": len({x for d in ids.values() for x in d.values()}),
        "rules_by_distinct_yaml": {
            s: Counter(rule for t in signals.values() for rule, _ in t[s])
            for s in SUITES
        },
    }
    a.out.mkdir()
    write(a.out / "signals.json", signals)
    write(a.out / "paired.json", {k: r for k, r in distinct.values()})
    write(a.out / "summary.json", stats)
    print(stats["unique"]["all"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for key in ("original", "root", "out"):
        p.add_argument(key, type=Path)
    main(p.parse_args())
