"""Reconstitute same-YAML interventions, validate input equality and result windows."""

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from pairs import compose, decode, digest, require, write

PIN = "185a1f767ebcb188088cb68a79501c196e9a66081d624a033a5136b874e8a475"


def read(p):
    return json.loads(p.read_bytes())


def validate_pair(code, other, decision):
    [formals] = re.findall(r"^MODULE sample\((.*)\)$", code, re.MULTILINE)
    names = formals.split(", ")
    require(len(names) == len(set(names)) and names.count(decision) == 1, "declaration")
    loc = names.index(decision)
    for label, binding in [("a", "TRUE"), ("b", "FALSE")]:
        [call] = re.findall(rf"^  {label} : sample\((.*)\);$", code, re.MULTILINE)
        expected = names.copy()
        expected[loc] = binding
        require(call.split(", ") == expected, "parameter")
    wrong = "  b : sample(" + call + ");"
    require(code.count(wrong) == 1 and call.count("FALSE") == 1, "replacement")
    require(
        code.replace(wrong, wrong.replace("FALSE", "TRUE")) == other,
        "extra intervention",
    )


def validate_log(d, r, keys):
    require(r == read(d / "result.json"), "record")
    for field, name in (
        ("base", "base.smv"),
        ("model", "pair.smv"),
        ("mapping", "base.smv.map.json"),
    ):
        require(r[field] == digest(d / name), "model hash")
    for method in ("sat", "backward"):
        result = r[method]
        cmd = d / (method + ".in")
        log = d / (method + ".log")
        require(
            result["commands"] == digest(cmd) and result["log"] == digest(log),
            "proof hash",
        )
        names = re.findall(r"^echo BEGIN_(\w+)_V16$", cmd.read_text(), re.MULTILINE)
        require(keys == names and len(keys) == len(set(keys)) == 17, "query labels")
        require(re.findall(r'-p "!v16_(\w+)"', cmd.read_text()) == keys, "command")
        body = log.read_text(errors="replace")
        values = decode(body, names, result["status"])
        require(
            not result["status"]
            and values == result["answers"]
            and "unknown" not in values.values(),
            "answers",
        )
        require(
            values["initial"] == values["ready"] == values["finished"] == "reach",
            "premises",
        )
        for name, answer in values.items():
            if answer == "reach":
                block = body.split(f"BEGIN_{name}_V16")[1].split(f"END_{name}_V16")[0]
                require("-> State:" in block, "trace")
    require(r["sat"]["answers"] == r["backward"]["answers"], "solver conflict")


def classify(status, has_explicit):
    if not has_explicit:
        return "no_site"
    ready = {q for q, v in status.items() if v == "reach"}
    require(
        not ready.intersection(
            {
                "prior_difference",
                "outcome_mismatch",
                "one_sided_done",
                "wrong_direction",
                "right_only",
            }
        ),
        "uncontrolled",
    )
    if "direct_both" in ready:
        require(
            not ready.intersection({"left_only", "direct_neither"}), "nonunique both"
        )
        return "both"
    if "left_only" in ready:
        return "conditional" if "direct_neither" in ready else "left"
    require("direct_neither" in ready, "unassigned")
    return "neither"


def main(a):
    p = a.root / "design/plan.json"
    require(digest(p) == PIN, "design")
    plan = read(p)
    runs = {}
    for mode in ("fork", "tie"):
        records = read(a.root / mode / "records.json")
        runs[mode] = {r["key"]: r for r in records}
        require(
            len(records) == len(plan) == 64 and set(runs[mode]) == set(plan), "cases"
        )
    counts = Counter()
    details = {}
    for key, case in plan.items():
        src = a.root / "design" / key
        require({f.name: digest(f) for f in src.iterdir()} == case["files"], "YAML")
        pair = {}
        for mode in runs:
            d = a.root / mode / key
            row = runs[mode][key]
            m = read(d / "base.smv.map.json")
            code = (d / "base.smv").read_text()
            product, keys = compose(code, m, key.split("-")[-1], mode == "tie")
            require(product == (d / "pair.smv").read_text(), "pair changed")
            validate_log(d, row, keys)
            pair[mode] = product
        for field in ("base", "mapping"):
            require(
                runs["fork"][key][field] == runs["tie"][key][field], "different base"
            )
        validate_pair(
            pair["fork"], pair["tie"], m["opaque_reads"]["sites"][0]["choice"]
        )
        status = runs["fork"][key]["sat"]["answers"]
        require(status == case["expected"], key)
        tied = runs["tie"][key]["sat"]["answers"]
        require(
            tied["direct_equal"] == "reach"
            and tied["left_only"]
            == tied["right_only"]
            == tied["paired_choice"]
            == "unreachable",
            "tie",
        )
        category = classify(status, bool(m["received_reads"]["explicit"]))
        counts[category] += 1
        details[key] = {
            "category": category,
            "received": status["received"],
            "paired_choice": status["paired_choice"],
            "authorized": status["paired_authorized"],
        }
    a.result.mkdir()
    write(a.result / "audit.json", {"by_case": details, "counts": counts})
    print(counts)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("result", type=Path)
    main(p.parse_args())
